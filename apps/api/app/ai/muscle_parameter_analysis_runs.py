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
