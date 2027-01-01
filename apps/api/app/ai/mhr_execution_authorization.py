"""MHR Runtime 动作执行授权门。

在服务端签名凭证、可信资产摘要和撤销检查完成前，MHR Rig 动作执行必须 fail closed。
通用非 MHR Rig 的既有沙盒动作流程不受此门影响。
"""
from __future__ import annotations

import hashlib
import json
import os

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    BodyRigRecord, MhrMappingReviewRecord, MhrReviewCredentialRecord,
)
from .mhr_review_credentials import (
    MhrReviewCredentialError, MhrReviewCredentialKeyring, verify_review_credential,
)
from .mhr_trusted_assets import MhrTrustedAssetError, MhrTrustedAssetStore, read_active_trusted_asset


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
            asset, _content = read_active_trusted_asset(
                db, asset_store, asset_id=asset_id, entity_id=entity_id, asset_kind=kind,
            )
        except (MhrTrustedAssetError, TypeError) as exc:
            raise MhrExecutionAuthorizationError(f"{kind} 可信资产复核失败") from exc
        if (binding.get("sha256") != asset.sha256
            or binding.get("revision") != asset.revision):
            raise MhrExecutionAuthorizationError(f"{kind} 资产摘要或版本与凭证不一致")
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
    db: Session, *, entity_id: str, rig_id: str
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
            asset, _content = read_active_trusted_asset(
                db, store, asset_id=asset_id, entity_id=entity_id, asset_kind=kind,
            )
            if binding.get("sha256") != asset.sha256 or binding.get("revision") != asset.revision:
                raise MhrExecutionAuthorizationError(f"{kind} 可信资产版本已变化")
        if (bindings["target_rig"]["sha256"] != rig.target_rig_asset_sha256
            or _rig_definition_sha256(rig) != rig.rig_definition_sha256):
            raise MhrExecutionAuthorizationError("Rig 定义或目标资产摘要已变化")
    except (MhrReviewCredentialError, MhrTrustedAssetError, OSError, ValueError) as exc:
        if isinstance(exc, MhrExecutionAuthorizationError):
            raise
        raise MhrExecutionAuthorizationError(f"MHR 执行凭证/资产复核失败：{exc}") from exc
    # Credential and asset integrity are now checked. Execution remains denied
    # until a versioned, server-owned action requirement registry is enforced.
    raise MhrExecutionAuthorizationError(
        "MHR 动作执行仍保持安全锁定：服务端版本化动作需求清单尚未接入"
    )
