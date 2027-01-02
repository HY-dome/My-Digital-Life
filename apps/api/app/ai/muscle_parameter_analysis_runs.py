"""可复现肌肉参数分析的固定输入清单准备；本模块不执行用户代码。"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    LifeRecord,
    MuscleExperimentalDataFileRecord,
    MuscleExperimentalDatasetRecord,
    MuscleExperimentProtocolRecord,
    MuscleParameterAnalysisRunRecord,
    MuscleParameterValidationFileRecord,
    MuscleParameterValidationRecord,
    MuscleProfileRecord,
)
from .muscle_experimental_data_files import (
    MuscleExperimentalDataFileError,
    MuscleExperimentalDataFileStore,
)
from .muscle_parameter_analysis_run_lifecycle import append_analysis_run_event, AnalysisRunLifecycleError
from .muscle_parameter_review import (
    muscle_parameter_evidence_sha256,
    muscle_parameter_evidence_snapshot,
)

_FILE_ROLE_MAP = {
    "raw_input": "raw_measurement",
    "processed_input": "processed_derivative",
    "protocol": "protocol",
    "calibration": "calibration",
    "analysis_code": "analysis_code",
    "dependency_lock": "metadata",
}
_REQUIRED_ROLES = {"raw_input", "analysis_code", "dependency_lock"}


class MuscleParameterAnalysisRunError(ValueError):
    """分析运行输入清单准备失败。"""


def _canonical_json(value: dict) -> bytes:
    try:
        return json.dumps(
            value, ensure_ascii=False, sort_keys=True,
            separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise MuscleParameterAnalysisRunError("分析输入清单不是有限且可规范化的 JSON") from exc


def prepare_muscle_parameter_analysis_run(
    db: Session,
    *,
    entity_id: str,
    validation_id: str,
    owner_user_id: str,
    store: MuscleExperimentalDataFileStore,
    now: datetime | None = None,
) -> MuscleParameterAnalysisRunRecord:
    """固定分析输入、代码与依赖摘要；只创建 prepared 记录，不启动执行器。"""
    life = db.scalar(select(LifeRecord).where(
        LifeRecord.entity_id == entity_id,
        LifeRecord.owner_user_id == owner_user_id,
    ).with_for_update())
    if life is None:
        raise MuscleParameterAnalysisRunError("Life 不存在或不属于当前所有者")

    validation = db.scalar(select(MuscleParameterValidationRecord).where(
        MuscleParameterValidationRecord.validation_id == validation_id,
        MuscleParameterValidationRecord.entity_id == entity_id,
        MuscleParameterValidationRecord.validator_user_id == owner_user_id,
    ).with_for_update())
    if validation is None:
        raise MuscleParameterAnalysisRunError("参数验证记录不存在或不属于当前所有者")
    if validation.status in {"revoked", "superseded"}:
        raise MuscleParameterAnalysisRunError("已撤销或已被替代的验证记录不能准备分析运行")

    dataset = db.scalar(select(MuscleExperimentalDatasetRecord).where(
        MuscleExperimentalDatasetRecord.dataset_id == validation.dataset_id,
        MuscleExperimentalDatasetRecord.entity_id == entity_id,
        MuscleExperimentalDatasetRecord.owner_user_id == owner_user_id,
    ).with_for_update())
    if dataset is None or dataset.status in {"restricted", "withdrawn"}:
        raise MuscleParameterAnalysisRunError("数据集不存在、所有者不匹配或已受限/撤回")

    protocol = db.scalar(select(MuscleExperimentProtocolRecord).where(
        MuscleExperimentProtocolRecord.protocol_id == validation.protocol_id,
        MuscleExperimentProtocolRecord.dataset_id == validation.dataset_id,
        MuscleExperimentProtocolRecord.entity_id == entity_id,
        MuscleExperimentProtocolRecord.created_by_user_id == owner_user_id,
    ).with_for_update())
    if protocol is None or protocol.status in {"restricted", "withdrawn"}:
        raise MuscleParameterAnalysisRunError("实验协议不存在、所有者不匹配或已受限/撤回")

    profile = db.scalar(select(MuscleProfileRecord).where(
        MuscleProfileRecord.muscle_id == validation.muscle_id,
        MuscleProfileRecord.entity_id == entity_id,
    ).with_for_update())
    if profile is None:
        raise MuscleParameterAnalysisRunError("肌肉参数配置不存在")
    current_snapshot_sha256 = muscle_parameter_evidence_sha256(
        muscle_parameter_evidence_snapshot(profile)
    )
    if current_snapshot_sha256 != validation.parameter_snapshot_sha256:
        raise MuscleParameterAnalysisRunError("当前肌肉参数快照与验证记录不一致")

    links = db.scalars(select(MuscleParameterValidationFileRecord).where(
        MuscleParameterValidationFileRecord.validation_id == validation_id,
    ).order_by(
        MuscleParameterValidationFileRecord.evidence_role,
        MuscleParameterValidationFileRecord.file_id,
    )).all()
    if not links:
        raise MuscleParameterAnalysisRunError("验证记录没有关联证据文件")

    files_manifest = []
    present_roles: set[str] = set()
    for link in links:
        file_record = db.scalar(select(MuscleExperimentalDataFileRecord).where(
            MuscleExperimentalDataFileRecord.file_id == link.file_id,
            MuscleExperimentalDataFileRecord.dataset_id == validation.dataset_id,
            MuscleExperimentalDataFileRecord.status == "active",
        ).with_for_update())
        if file_record is None or _FILE_ROLE_MAP.get(link.evidence_role) != file_record.file_role:
            raise MuscleParameterAnalysisRunError("证据文件不存在、已失效或文件角色不匹配")
        if link.evidence_role == "analysis_code" and (
            file_record.processing_code_commit != validation.analysis_code_commit
        ):
            raise MuscleParameterAnalysisRunError("分析代码文件 Git commit 与验证记录不匹配")
        if link.evidence_role == "dependency_lock" and (
            file_record.sha256 != validation.dependency_lock_sha256
        ):
            raise MuscleParameterAnalysisRunError("依赖锁文件摘要与验证记录不匹配")
        try:
            store.read_verified(
                file_record.storage_key, file_record.sha256, file_record.byte_length,
            )
        except MuscleExperimentalDataFileError as exc:
            raise MuscleParameterAnalysisRunError(
                f"{link.evidence_role} 证据文件回读校验失败"
            ) from exc
        present_roles.add(link.evidence_role)
        files_manifest.append({
            "file_id": file_record.file_id,
            "evidence_role": link.evidence_role,
            "file_role": file_record.file_role,
            "sha256": file_record.sha256,
            "byte_length": file_record.byte_length,
            "processing_code_commit": file_record.processing_code_commit,
        })
    if not _REQUIRED_ROLES.issubset(present_roles):
        raise MuscleParameterAnalysisRunError("缺少原始输入、分析代码或依赖锁文件")

    manifest = {
        "schema_version": "muscle-analysis-input-manifest-v1",
        "validation_id": validation.validation_id,
        "entity_id": entity_id,
        "dataset_id": dataset.dataset_id,
        "protocol_id": protocol.protocol_id,
        "muscle_id": validation.muscle_id,
        "parameter_snapshot_sha256": current_snapshot_sha256,
        "analysis_code_commit": validation.analysis_code_commit,
        "dependency_lock_sha256": validation.dependency_lock_sha256,
        "split_rule": validation.split_rule_json,
        "target_metrics": validation.target_metrics_json,
        "acceptance_thresholds": validation.acceptance_thresholds_json,
        "scope": validation.scope_json,
        "files": files_manifest,
    }
    manifest_bytes = _canonical_json(manifest)
    run = MuscleParameterAnalysisRunRecord(
        run_id=str(uuid4()),
        entity_id=entity_id,
        validation_id=validation_id,
        owner_user_id=owner_user_id,
        status="prepared",
        manifest_schema_version="muscle-analysis-input-manifest-v1",
        input_manifest_json=manifest,
        input_manifest_sha256=hashlib.sha256(manifest_bytes).hexdigest(),
        analysis_code_commit=validation.analysis_code_commit,
        dependency_lock_sha256=validation.dependency_lock_sha256,
        created_at=now or datetime.now(timezone.utc),
    )
    db.add(run)
    db.flush()
    return run



def queue_muscle_parameter_analysis_run(db: Session, *, entity_id: str, validation_id: str,
    run_id: str, owner_user_id: str, store: MuscleExperimentalDataFileStore,
    now: datetime | None = None) -> dict:
    """重新核验固定输入后，将所有者准备的运行原子入队。"""
    run = db.scalar(select(MuscleParameterAnalysisRunRecord).where(
        MuscleParameterAnalysisRunRecord.run_id == run_id,
        MuscleParameterAnalysisRunRecord.entity_id == entity_id,
        MuscleParameterAnalysisRunRecord.validation_id == validation_id,
        MuscleParameterAnalysisRunRecord.owner_user_id == owner_user_id,
    ).with_for_update())
    if run is None or run.status != "prepared":
        raise MuscleParameterAnalysisRunError("分析运行不存在、不属于当前所有者或不是 prepared 状态")
    manifest = run.input_manifest_json
    if (run.manifest_schema_version != "muscle-analysis-input-manifest-v1"
        or not isinstance(manifest, dict)
        or hashlib.sha256(_canonical_json(manifest)).hexdigest() != run.input_manifest_sha256
        or manifest.get("schema_version") != run.manifest_schema_version
        or manifest.get("entity_id") != entity_id
        or manifest.get("validation_id") != validation_id):
        raise MuscleParameterAnalysisRunError("分析输入清单摘要、版本或身份校验失败")
    validation = db.scalar(select(MuscleParameterValidationRecord).where(
        MuscleParameterValidationRecord.validation_id == validation_id,
        MuscleParameterValidationRecord.entity_id == entity_id,
        MuscleParameterValidationRecord.validator_user_id == owner_user_id,
    ).with_for_update())
    if validation is None or validation.status in {"revoked", "superseded"}:
        raise MuscleParameterAnalysisRunError("验证记录不存在、已撤销或已被替代")
    if (manifest.get("muscle_id") != validation.muscle_id
        or manifest.get("parameter_snapshot_sha256") != validation.parameter_snapshot_sha256
        or manifest.get("analysis_code_commit") != validation.analysis_code_commit
        or manifest.get("dependency_lock_sha256") != validation.dependency_lock_sha256
        or run.analysis_code_commit != validation.analysis_code_commit
        or run.dependency_lock_sha256 != validation.dependency_lock_sha256):
        raise MuscleParameterAnalysisRunError("固定参数快照、分析代码或依赖锁与验证记录不一致")
    profile = db.scalar(select(MuscleProfileRecord).where(
        MuscleProfileRecord.muscle_id == validation.muscle_id,
        MuscleProfileRecord.entity_id == entity_id,
    ).with_for_update())
    if profile is None or muscle_parameter_evidence_sha256(muscle_parameter_evidence_snapshot(profile)) != validation.parameter_snapshot_sha256:
        raise MuscleParameterAnalysisRunError("当前肌肉参数快照已变化，不能提交旧运行")
    dataset = db.scalar(select(MuscleExperimentalDatasetRecord).where(
        MuscleExperimentalDatasetRecord.dataset_id == validation.dataset_id,
        MuscleExperimentalDatasetRecord.entity_id == entity_id,
        MuscleExperimentalDatasetRecord.owner_user_id == owner_user_id,
    ).with_for_update())
    if dataset is None or dataset.status in {"restricted", "withdrawn"} or manifest.get("dataset_id") != validation.dataset_id:
        raise MuscleParameterAnalysisRunError("数据集不存在、所有者不匹配或已受限/撤回")
    protocol = db.scalar(select(MuscleExperimentProtocolRecord).where(
        MuscleExperimentProtocolRecord.protocol_id == validation.protocol_id,
        MuscleExperimentProtocolRecord.dataset_id == validation.dataset_id,
        MuscleExperimentProtocolRecord.entity_id == entity_id,
        MuscleExperimentProtocolRecord.created_by_user_id == owner_user_id,
    ).with_for_update())
    if protocol is None or protocol.status in {"restricted", "withdrawn"} or manifest.get("protocol_id") != protocol.protocol_id:
        raise MuscleParameterAnalysisRunError("实验协议不存在、已受限或不属于当前所有者")
    entries = manifest.get("files")
    if not isinstance(entries, list) or not entries:
        raise MuscleParameterAnalysisRunError("分析输入清单没有文件条目")
    expected_links = {(item.get("file_id"), item.get("evidence_role")) for item in entries if isinstance(item, dict)}
    actual_links = {(link.file_id, link.evidence_role) for link in db.scalars(
        select(MuscleParameterValidationFileRecord).where(
            MuscleParameterValidationFileRecord.validation_id == validation_id,
        )
    ).all()}
    if expected_links != actual_links or len(expected_links) != len(entries):
        raise MuscleParameterAnalysisRunError("固定输入清单未完整、唯一地覆盖验证记录证据集合")
    seen, roles, total_bytes = set(), set(), 0
    for item in entries:
        if not isinstance(item, dict):
            raise MuscleParameterAnalysisRunError("分析输入清单文件条目无效")
        file_id, evidence_role = item.get("file_id"), item.get("evidence_role")
        if not isinstance(file_id, str) or not file_id or file_id in seen or not isinstance(evidence_role, str):
            raise MuscleParameterAnalysisRunError("分析输入清单包含重复或无效文件标识")
        seen.add(file_id)
        record = db.scalar(select(MuscleExperimentalDataFileRecord).where(
            MuscleExperimentalDataFileRecord.file_id == file_id,
            MuscleExperimentalDataFileRecord.dataset_id == dataset.dataset_id,
            MuscleExperimentalDataFileRecord.status == "active",
        ).with_for_update())
        if record is None or _FILE_ROLE_MAP.get(evidence_role) != record.file_role:
            raise MuscleParameterAnalysisRunError("输入证据文件不存在、已失效或角色不匹配")
        link = db.scalar(select(MuscleParameterValidationFileRecord).where(
            MuscleParameterValidationFileRecord.validation_id == validation_id,
            MuscleParameterValidationFileRecord.file_id == file_id,
            MuscleParameterValidationFileRecord.evidence_role == evidence_role,
        ))
        if link is None:
            raise MuscleParameterAnalysisRunError("输入文件不属于验证记录的证据集合")
        if (item.get("file_role") != record.file_role or item.get("sha256") != record.sha256
            or item.get("byte_length") != record.byte_length
            or item.get("processing_code_commit") != record.processing_code_commit):
            raise MuscleParameterAnalysisRunError("输入文件元数据与固定清单不一致")
        if not 0 < record.byte_length <= 100 * 1024 * 1024:
            raise MuscleParameterAnalysisRunError("输入文件超过单文件 100 MiB 限制")
        total_bytes += record.byte_length
        if total_bytes > 512 * 1024 * 1024:
            raise MuscleParameterAnalysisRunError("分析输入文件总量超过 512 MiB 限制")
        if evidence_role == "analysis_code" and record.processing_code_commit != validation.analysis_code_commit:
            raise MuscleParameterAnalysisRunError("分析代码文件 commit 与验证记录不一致")
        if evidence_role == "dependency_lock" and record.sha256 != validation.dependency_lock_sha256:
            raise MuscleParameterAnalysisRunError("依赖锁文件摘要与验证记录不一致")
        try:
            store.read_verified(record.storage_key, record.sha256, record.byte_length)
        except MuscleExperimentalDataFileError as exc:
            raise MuscleParameterAnalysisRunError("输入文件回读或 SHA-256 校验失败") from exc
        roles.add(evidence_role)
    if not _REQUIRED_ROLES.issubset(roles):
        raise MuscleParameterAnalysisRunError("输入清单缺少原始输入、分析代码或依赖锁文件")
    try:
        event = append_analysis_run_event(db, run_id=run_id, actor_id=owner_user_id,
            to_status="queued", reason="所有者提交任务；固定输入、证据归属与文件摘要已重新核验", now=now)
        db.flush()
    except AnalysisRunLifecycleError as exc:
        raise MuscleParameterAnalysisRunError("分析运行生命周期不允许入队") from exc
    return event
