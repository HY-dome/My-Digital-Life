"""分析运行结果产物登记、内容摘要校验与所有者读取。"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    MuscleParameterAnalysisRunArtifactRecord,
    MuscleParameterAnalysisRunRecord,
)
from .muscle_experimental_data_files import (
    MuscleExperimentalDataFileError,
    MuscleExperimentalDataFileStore,
)
from .muscle_parameter_analysis_run_lifecycle import (
    AnalysisRunLifecycleError,
    read_analysis_run_event_chain,
)

ARTIFACT_ROLES = {
    "metrics_json",
    "validation_report_json",
    "predictions_csv",
    "trajectory_npz",
    "stdout_log",
    "stderr_log",
}
JSON_ARTIFACT_ROLES = {"metrics_json", "validation_report_json"}
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
MAX_ARTIFACT_METADATA_BYTES = 64 * 1024


class AnalysisRunArtifactError(ValueError):
    """分析运行结果产物登记或读取失败。"""


def _canonical_json(value: dict) -> bytes:
    if not isinstance(value, dict):
        raise AnalysisRunArtifactError("产物元数据必须是 JSON 对象")
    try:
        encoded = json.dumps(
            value, ensure_ascii=False, sort_keys=True,
            separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise AnalysisRunArtifactError("产物元数据必须是有限且可规范化的 JSON") from exc
    if len(encoded) > MAX_ARTIFACT_METADATA_BYTES:
        raise AnalysisRunArtifactError("产物元数据超过 64 KiB 限制")
    return encoded


def register_analysis_run_artifact(
    db: Session,
    store: MuscleExperimentalDataFileStore,
    *,
    run_id: str,
    actor_id: str,
    artifact_role: str,
    content: bytes,
    schema_version: str,
    media_type: str | None = None,
    metadata: dict | None = None,
    now: datetime | None = None,
) -> MuscleParameterAnalysisRunArtifactRecord:
    """仅允许运行中的任务登记结果；对象先落盘并回读校验，再创建不可变目录记录。"""
    if not isinstance(run_id, str) or not run_id or len(run_id) > 36:
        raise AnalysisRunArtifactError("分析运行标识无效")
    if not isinstance(actor_id, str) or not actor_id.strip() or len(actor_id) > 128:
        raise AnalysisRunArtifactError("执行器身份无效")
    if not isinstance(artifact_role, str) or artifact_role not in ARTIFACT_ROLES:
        raise AnalysisRunArtifactError("不支持的分析结果产物角色")
    if not isinstance(schema_version, str) or not schema_version.strip() or len(schema_version) > 64:
        raise AnalysisRunArtifactError("产物 schema_version 无效")
    if not isinstance(content, bytes) or not content:
        raise AnalysisRunArtifactError("分析结果产物不能为空")
    if media_type is not None and (
        not isinstance(media_type, str) or not media_type.strip()
        or len(media_type) > 255 or "\r" in media_type or "\n" in media_type
    ):
        raise AnalysisRunArtifactError("产物媒体类型无效")

    metadata_bytes = _canonical_json({} if metadata is None else metadata)
    metadata_value = json.loads(metadata_bytes)
    if artifact_role in JSON_ARTIFACT_ROLES:
        try:
            decoded = json.loads(
                content.decode("utf-8"),
                parse_constant=lambda value: (_ for _ in ()).throw(
                    ValueError(f"非有限 JSON 常量：{value}")
                ),
            )
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            raise AnalysisRunArtifactError("JSON 产物必须是有效 UTF-8 JSON") from exc
        if not isinstance(decoded, dict):
            raise AnalysisRunArtifactError("JSON 产物顶层必须是对象")

    run = db.scalar(select(MuscleParameterAnalysisRunRecord).where(
        MuscleParameterAnalysisRunRecord.run_id == run_id,
    ).with_for_update())
    if run is None:
        raise AnalysisRunArtifactError("分析运行记录不存在")

    try:
        chain = read_analysis_run_event_chain(db, run_id=run_id)
    except AnalysisRunLifecycleError as exc:
        raise AnalysisRunArtifactError("分析运行生命周期事件链校验失败") from exc
    if not chain or chain[-1]["to_status"] != "running":
        raise AnalysisRunArtifactError("只有 running 状态的分析运行可以登记结果产物")

    digest = hashlib.sha256(content).hexdigest()
    existing = db.scalar(select(MuscleParameterAnalysisRunArtifactRecord).where(
        MuscleParameterAnalysisRunArtifactRecord.run_id == run_id,
        MuscleParameterAnalysisRunArtifactRecord.artifact_role == artifact_role,
        MuscleParameterAnalysisRunArtifactRecord.sha256 == digest,
    ))
    if existing is not None:
        if (
            existing.schema_version != schema_version
            or existing.byte_length != len(content)
            or existing.metadata_json != metadata_value
            or existing.media_type != media_type
        ):
            raise AnalysisRunArtifactError("相同产物内容摘要已登记，但元数据不一致")
        try:
            stored = store.read_verified(existing.storage_key, existing.sha256, existing.byte_length)
        except MuscleExperimentalDataFileError as exc:
            raise AnalysisRunArtifactError("已登记产物回读校验失败") from exc
        if stored != content:
            raise AnalysisRunArtifactError("已登记产物内容与提交内容不一致")
        return existing

    try:
        stored_digest, storage_key, byte_length = store.put(content)
        verified = store.read_verified(storage_key, stored_digest, byte_length)
    except MuscleExperimentalDataFileError as exc:
        raise AnalysisRunArtifactError("结果产物对象存储或回读校验失败") from exc
    if stored_digest != digest or verified != content:
        raise AnalysisRunArtifactError("结果产物写入后的 SHA-256 回读校验失败")

    record = MuscleParameterAnalysisRunArtifactRecord(
        artifact_id=str(uuid4()),
        run_id=run_id,
        artifact_role=artifact_role,
        schema_version=schema_version,
        storage_key=storage_key,
        sha256=digest,
        byte_length=byte_length,
        media_type=media_type,
        metadata_json=metadata_value,
        created_by_actor_id=actor_id.strip(),
        created_at=now or datetime.now(timezone.utc),
    )
    db.add(record)
    db.flush()
    return record


def list_owned_analysis_run_artifacts(
    db: Session, *, run_id: str, owner_user_id: str,
) -> list[MuscleParameterAnalysisRunArtifactRecord]:
    run = db.scalar(select(MuscleParameterAnalysisRunRecord).where(
        MuscleParameterAnalysisRunRecord.run_id == run_id,
        MuscleParameterAnalysisRunRecord.owner_user_id == owner_user_id,
    ))
    if run is None:
        raise AnalysisRunArtifactError("分析运行记录不存在或不属于当前用户")
    return list(db.scalars(
        select(MuscleParameterAnalysisRunArtifactRecord)
        .where(MuscleParameterAnalysisRunArtifactRecord.run_id == run_id)
        .order_by(
            MuscleParameterAnalysisRunArtifactRecord.artifact_role,
            MuscleParameterAnalysisRunArtifactRecord.created_at,
        )
    ).all())


def read_owned_analysis_run_artifact(
    db: Session,
    store: MuscleExperimentalDataFileStore,
    *,
    artifact_id: str,
    owner_user_id: str,
) -> tuple[MuscleParameterAnalysisRunArtifactRecord, bytes]:
    record = db.scalar(
        select(MuscleParameterAnalysisRunArtifactRecord)
        .join(
            MuscleParameterAnalysisRunRecord,
            MuscleParameterAnalysisRunRecord.run_id
            == MuscleParameterAnalysisRunArtifactRecord.run_id,
        )
        .where(
            MuscleParameterAnalysisRunArtifactRecord.artifact_id == artifact_id,
            MuscleParameterAnalysisRunRecord.owner_user_id == owner_user_id,
        )
    )
    if record is None:
        raise AnalysisRunArtifactError("分析结果产物不存在或不属于当前用户")
    try:
        content = store.read_verified(record.storage_key, record.sha256, record.byte_length)
    except MuscleExperimentalDataFileError as exc:
        raise AnalysisRunArtifactError("分析结果产物回读校验失败") from exc
    return record, content
