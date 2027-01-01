"""MHR Runtime 动作执行授权门。

在服务端签名凭证、可信资产摘要和撤销检查完成前，MHR Rig 动作执行必须 fail closed。
通用非 MHR Rig 的既有沙盒动作流程不受此门影响。
"""
from __future__ import annotations

import hashlib
import json
import math
import os

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    BodyRigRecord, MhrMappingReviewRecord, MhrReviewCredentialRecord, MuscleProfileRecord,
)
from .mhr_review_credentials import (
    MhrReviewCredentialError, MhrReviewCredentialKeyring, verify_review_credential,
)
from .mhr_trusted_assets import MhrTrustedAssetError, MhrTrustedAssetStore, read_active_trusted_asset
from .mhr_action_requirements import (
    MhrActionRequirementError, resolve_mhr_action_requirement,
    verify_mhr_action_requirement_coverage,
)
from .muscle_parameter_calibration import (
    find_active_muscle_calibration,
)
from .muscle_parameter_review import (
    muscle_parameter_evidence_sha256, muscle_parameter_evidence_snapshot,
)


class MhrExecutionAuthorizationError(PermissionError):
    """MHR Runtime 缺少可验证执行凭证。"""


def _rig_definition_sha256(rig: BodyRigRecord) -> str:
    canonical = json.dumps({
        "rig_format": rig.rig_format,
        "joint_count": rig.joint_count,
        "hierarchy": rig.hierarchy,
        "rest_pose": rig.rest_pose,
        "joint_limits": rig.joint_limits or {},
    }, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _verify_target_rig_asset_matches_registered_rig(
    content: bytes, rig: BodyRigRecord,
) -> None:
    """将可信 Rest Rig JSON 与已注册 Rig 的完整局部骨架逐关节比对。"""
    try:
        document = json.loads(content.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MhrExecutionAuthorizationError("目标 Rig 可信资产不是有效 UTF-8 JSON") from exc
    joints = document.get("joints") if isinstance(document, dict) else None
    if (
        rig.joint_count != 127 or not isinstance(joints, list)
        or len(joints) != 127 or len(joints) != rig.joint_count
    ):
        raise MhrExecutionAuthorizationError("MHR 目标 Rig 可信资产与已注册 Rig 必须恰好包含127个关节")
    if (
        not isinstance(joints[0], dict)
        or joints[0].get("name") != "body_world"
        or joints[0].get("parentIndex") != -1
    ):
        raise MhrExecutionAuthorizationError("MHR 目标 Rig 可信资产必须以 body_world 作为唯一根关节")
    if len(rig.hierarchy) != rig.joint_count or len(rig.rest_pose) != rig.joint_count:
        raise MhrExecutionAuthorizationError("已注册 Rig 的层级或静止姿态记录不完整")
    for index, (asset_joint, hierarchy, rest) in enumerate(
        zip(joints, rig.hierarchy, rig.rest_pose)
    ):
        if not isinstance(asset_joint, dict):
            raise MhrExecutionAuthorizationError(f"目标 Rig 资产第 {index} 项关节格式无效")
        if (
            asset_joint.get("name") != hierarchy.get("name")
            or asset_joint.get("parentIndex") != hierarchy.get("parent_index")
        ):
            raise MhrExecutionAuthorizationError(
                f"目标 Rig 资产与已注册 Rig 的关节身份/层级不一致（索引 {index}）"
            )
        position = asset_joint.get("position")
        quaternion = asset_joint.get("quaternion")
        scale = asset_joint.get("scale")
        expected_position = rest.get("local_position_m")
        expected_quaternion = rest.get("local_rotation_xyzw")
        expected_scale = rest.get("local_scale")
        if not (
            isinstance(position, list) and len(position) == 3
            and isinstance(quaternion, list) and len(quaternion) == 4
            and isinstance(scale, list) and len(scale) == 3
            and isinstance(expected_position, list) and len(expected_position) == 3
            and isinstance(expected_quaternion, list) and len(expected_quaternion) == 4
            and isinstance(expected_scale, (int, float)) and not isinstance(expected_scale, bool)
        ):
            raise MhrExecutionAuthorizationError(
                f"目标 Rig 资产与已注册 Rig 的静止变换字段不完整（索引 {index}）"
            )
        pairs = [
            (position, expected_position),
            (quaternion, expected_quaternion),
            (scale, [expected_scale] * 3),
        ]
        for actual, expected in pairs:
            if any(
                isinstance(a, bool) or not isinstance(a, (int, float))
                or not math.isfinite(float(a))
                or isinstance(e, bool) or not isinstance(e, (int, float))
                or not math.isfinite(float(e))
                or not math.isclose(float(a), float(e), rel_tol=1e-8, abs_tol=1e-8)
                for a, e in zip(actual, expected)
            ):
                raise MhrExecutionAuthorizationError(
                    f"目标 Rig 资产与已注册 Rig 的静止变换不一致（索引 {index}）"
                )


def bind_mhr_rig_review_credential(
    db: Session, *, entity_id: str, simulation_id: str, rig_id: str,
    credential_id: str, keyring: MhrReviewCredentialKeyring,
    asset_store: MhrTrustedAssetStore,
) -> BodyRigRecord:
    rig = db.scalar(select(BodyRigRecord).where(
        BodyRigRecord.rig_id == rig_id,
        BodyRigRecord.entity_id == entity_id,
        BodyRigRecord.simulation_id == simulation_id,
    ).with_for_update())
    if rig is None:
        raise MhrExecutionAuthorizationError("MHR Rig 不存在或不属于指定模拟")
    if rig.rig_format != "mhr_global_converted_v1":
        raise MhrExecutionAuthorizationError("审核凭证只能绑定 MHR 转换 Rig")
    if rig.mapping_credential_id is not None or rig.mapping_review_id is not None:
        raise MhrExecutionAuthorizationError("Rig 已绑定审核凭证；绑定不可覆盖")
    credential = db.scalar(select(MhrReviewCredentialRecord).where(
        MhrReviewCredentialRecord.credential_id == credential_id,
        MhrReviewCredentialRecord.entity_id == entity_id,
    ).with_for_update())
    if credential is None:
        raise MhrExecutionAuthorizationError("MHR 审核凭证不存在或不属于当前 Life")
    try:
        payload = verify_review_credential(credential, keyring)
    except MhrReviewCredentialError as exc:
        raise MhrExecutionAuthorizationError(f"审核凭证验证失败：{exc}") from exc
    review = db.scalar(select(MhrMappingReviewRecord).where(
        MhrMappingReviewRecord.review_id == credential.review_id,
        MhrMappingReviewRecord.entity_id == entity_id,
    ).with_for_update())
    if review is None or review.decision != "approved":
        raise MhrExecutionAuthorizationError("凭证对应的映射审核记录不存在或未批准")
    if (payload.get("mapping_document_sha256") != review.mapping_document_sha256
        or payload.get("model_family") != review.model_family
        or payload.get("document_revision") != review.document_revision):
        raise MhrExecutionAuthorizationError("审核文档摘要、模型范围或修订版本与签名凭证不一致")
    expected_asset_ids = {
        "source_model": review.source_model_asset_id,
        "reference_pose": review.reference_pose_asset_id,
        "target_rig": review.target_rig_asset_id,
        "metadata": review.metadata_asset_id,
    }
    bindings = payload.get("asset_bindings")
    if not isinstance(bindings, dict):
        raise MhrExecutionAuthorizationError("凭证缺少可信资产绑定")
    for kind, asset_id in expected_asset_ids.items():
        binding = bindings.get(kind)
        if not isinstance(binding, dict) or binding.get("asset_id") != asset_id:
            raise MhrExecutionAuthorizationError(f"{kind} 资产 ID 与审核记录不一致")
        try:
            asset, content = read_active_trusted_asset(
                db, asset_store, asset_id=asset_id, entity_id=entity_id, asset_kind=kind,
            )
        except (MhrTrustedAssetError, TypeError) as exc:
            raise MhrExecutionAuthorizationError(f"{kind} 可信资产复核失败") from exc
        if (binding.get("sha256") != asset.sha256
            or binding.get("revision") != asset.revision):
            raise MhrExecutionAuthorizationError(f"{kind} 资产摘要或版本与凭证不一致")
        if kind == "target_rig":
            _verify_target_rig_asset_matches_registered_rig(content, rig)
    target_binding = bindings["target_rig"]
    rig.mapping_review_id = review.review_id
    rig.mapping_credential_id = credential.credential_id
    rig.target_rig_asset_id = review.target_rig_asset_id
    rig.target_rig_asset_sha256 = target_binding["sha256"]
    rig.mapping_document_sha256 = review.mapping_document_sha256
    rig.rig_definition_sha256 = _rig_definition_sha256(rig)
    db.flush()
    return rig


def require_mhr_execution_credential(
    db: Session, *, entity_id: str, rig_id: str, action_plan: dict | None = None
) -> None:
    rig = db.scalar(select(BodyRigRecord).where(
        BodyRigRecord.rig_id == rig_id,
        BodyRigRecord.entity_id == entity_id,
    ).with_for_update())
    if rig is None:
        raise MhrExecutionAuthorizationError("MHR Runtime rig is unavailable")
    if rig.rig_format != "mhr_global_converted_v1":
        return
    if not all((
        rig.mapping_review_id, rig.mapping_credential_id, rig.target_rig_asset_id,
        rig.target_rig_asset_sha256, rig.mapping_document_sha256, rig.rig_definition_sha256,
    )):
        raise MhrExecutionAuthorizationError(
            "MHR 动作执行已安全锁定：Rig 尚未绑定服务端签名映射凭证"
        )
    raw_keyring = os.getenv("MHR_REVIEW_CREDENTIAL_HMAC_KEYRING_JSON", "")
    asset_root = os.getenv("MHR_TRUSTED_ASSET_ROOT", "")
    try:
        keyring = MhrReviewCredentialKeyring.from_json(raw_keyring)
        if not asset_root:
            raise MhrTrustedAssetError("可信资产存储根目录未配置")
        store = MhrTrustedAssetStore(asset_root)
        credential = db.scalar(select(MhrReviewCredentialRecord).where(
            MhrReviewCredentialRecord.credential_id == rig.mapping_credential_id,
            MhrReviewCredentialRecord.review_id == rig.mapping_review_id,
            MhrReviewCredentialRecord.entity_id == entity_id,
        ).with_for_update())
        if credential is None:
            raise MhrExecutionAuthorizationError("Rig 绑定的审核凭证不存在")
        payload = verify_review_credential(credential, keyring)
        review = db.scalar(select(MhrMappingReviewRecord).where(
            MhrMappingReviewRecord.review_id == rig.mapping_review_id,
            MhrMappingReviewRecord.entity_id == entity_id,
        ).with_for_update())
        if review is None or review.decision != "approved":
            raise MhrExecutionAuthorizationError("Rig 对应映射审核已撤销或未批准")
        if (payload.get("mapping_document_sha256") != review.mapping_document_sha256
            or payload.get("model_family") != review.model_family
            or payload.get("document_revision") != review.document_revision
            or review.mapping_document_sha256 != rig.mapping_document_sha256
            or review.target_rig_asset_id != rig.target_rig_asset_id):
            raise MhrExecutionAuthorizationError("Rig、审核文档或目标资产绑定不一致")
        bindings = payload.get("asset_bindings")
        kinds = {
            "source_model": review.source_model_asset_id,
            "reference_pose": review.reference_pose_asset_id,
            "target_rig": review.target_rig_asset_id,
            "metadata": review.metadata_asset_id,
        }
        for kind, asset_id in kinds.items():
            binding = bindings.get(kind) if isinstance(bindings, dict) else None
            if not isinstance(binding, dict) or binding.get("asset_id") != asset_id:
                raise MhrExecutionAuthorizationError(f"{kind} 凭证资产绑定不一致")
            asset, content = read_active_trusted_asset(
                db, store, asset_id=asset_id, entity_id=entity_id, asset_kind=kind,
            )
            if binding.get("sha256") != asset.sha256 or binding.get("revision") != asset.revision:
                raise MhrExecutionAuthorizationError(f"{kind} 可信资产版本已变化")
            if kind == "target_rig":
                _verify_target_rig_asset_matches_registered_rig(content, rig)
        if (bindings["target_rig"]["sha256"] != rig.target_rig_asset_sha256
            or _rig_definition_sha256(rig) != rig.rig_definition_sha256):
            raise MhrExecutionAuthorizationError("Rig 定义或目标资产摘要已变化")
    except (MhrReviewCredentialError, MhrTrustedAssetError, OSError, ValueError) as exc:
        if isinstance(exc, MhrExecutionAuthorizationError):
            raise
        raise MhrExecutionAuthorizationError(f"MHR 执行凭证/资产复核失败：{exc}") from exc
    # 动作需求仅来自服务端版本化清单；客户端注册表和请求体中的关节清单不可信。
    try:
        requirement = resolve_mhr_action_requirement(action_plan)
        mapping_document = json.loads(review.mapping_document_json)
        profiles = db.scalars(select(MuscleProfileRecord).where(
            MuscleProfileRecord.entity_id == entity_id,
            MuscleProfileRecord.rig_id == rig_id,
        )).all()
        profile_index = {}
        for item in profiles:
            calibration = find_active_muscle_calibration(db, item)
            profile_index[item.name] = {
                "parameter_source_type": item.parameter_source_type,
                "parameter_source_sha256": item.parameter_source_sha256,
                "parameter_snapshot_sha256": muscle_parameter_evidence_sha256(
                    muscle_parameter_evidence_snapshot(item)
                ),
                "calibration_record": ({
                    "decision": calibration.decision,
                    "status": calibration.status,
                    "validation_level": calibration.validation_level,
                    "review_scope": calibration.review_scope,
                    "parameter_snapshot_sha256": calibration.parameter_snapshot_sha256,
                    "evidence_sha256": calibration.evidence_sha256,
                } if calibration is not None else None),
            }
        verify_mhr_action_requirement_coverage(
            requirement,
            mapping_document=mapping_document,
            action_plan=action_plan,
            muscle_profiles=profile_index,
            rig_joint_names={item["name"] for item in rig.hierarchy if isinstance(item, dict)},
        )
    except (MhrActionRequirementError, json.JSONDecodeError) as exc:
        raise MhrExecutionAuthorizationError(f"MHR 动作需求核验失败：{exc}") from exc
    # 只有覆盖验证通过后，后续独立动作安全门才可评估；此模块不执行致动器。
