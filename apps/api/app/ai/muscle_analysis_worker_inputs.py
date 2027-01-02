"""租约绑定的分析 Worker 输入清单与文件读取。"""
from __future__ import annotations
import hashlib
import json
import re
from sqlalchemy import select
from sqlalchemy.orm import Session
from ..models import (
    MuscleAnalysisWorkerCredentialRecord, MuscleExperimentalDataFileRecord,
    MuscleExperimentalDatasetRecord, MuscleExperimentProtocolRecord, MuscleParameterAnalysisRunRecord,
    MuscleParameterValidationFileRecord, MuscleParameterValidationRecord,
)
from .muscle_analysis_worker_auth import WORKER_SCOPE_INPUT_READ
from .muscle_analysis_worker_leases import validate_analysis_worker_lease
from .muscle_parameter_analysis_run_lifecycle import AnalysisRunLifecycleError, read_analysis_run_event_chain
from .muscle_experimental_data_files import MuscleExperimentalDataFileError, MuscleExperimentalDataFileStore

MAX_WORKER_INPUT_FILE_BYTES = 100 * 1024 * 1024
MAX_WORKER_INPUT_TOTAL_BYTES = 512 * 1024 * 1024

class AnalysisWorkerInputError(ValueError):
    """Worker 输入清单或输入文件无效、越权或已失效。"""

def _canonical_manifest(manifest: dict) -> bytes:
    if not isinstance(manifest, dict):
        raise AnalysisWorkerInputError("分析输入清单必须是 JSON 对象")
    try:
        return json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise AnalysisWorkerInputError("分析输入清单不是有效规范 JSON") from exc

def verify_worker_manifest_integrity(manifest: dict, expected_sha256: str) -> None:
    if not isinstance(expected_sha256, str) or len(expected_sha256) != 64:
        raise AnalysisWorkerInputError("分析输入清单摘要格式无效")
    if hashlib.sha256(_canonical_manifest(manifest)).hexdigest() != expected_sha256:
        raise AnalysisWorkerInputError("分析输入清单 SHA-256 校验失败")
    if manifest.get("schema_version") != "muscle-analysis-input-manifest-v1":
        raise AnalysisWorkerInputError("不支持的分析输入清单版本")
    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        raise AnalysisWorkerInputError("分析输入清单没有文件条目")
    seen, total = set(), 0
    for item in files:
        if not isinstance(item, dict):
            raise AnalysisWorkerInputError("分析输入清单文件条目格式无效")
        file_id, size, digest = item.get("file_id"), item.get("byte_length"), item.get("sha256")
        if (not isinstance(file_id, str) or not re.fullmatch(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$", file_id) or file_id in seen
            or isinstance(size, bool) or not isinstance(size, int) or size <= 0
            or size > MAX_WORKER_INPUT_FILE_BYTES or not isinstance(digest, str)
            or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest)):
            raise AnalysisWorkerInputError("分析输入清单包含重复或无效文件元数据")
        seen.add(file_id)
        total += size
    if total > MAX_WORKER_INPUT_TOTAL_BYTES:
        raise AnalysisWorkerInputError("分析输入文件总量超过 512 MiB 限制")

def _authorize(db: Session, *, run_id: str, worker_id: str, credential_id: str, lease_token: str):
    lease = validate_analysis_worker_lease(db, run_id=run_id, worker_id=worker_id, credential_id=credential_id, lease_token=lease_token)
    credential = db.scalar(select(MuscleAnalysisWorkerCredentialRecord).where(
        MuscleAnalysisWorkerCredentialRecord.credential_id == lease.credential_id,
        MuscleAnalysisWorkerCredentialRecord.worker_id == worker_id,
        MuscleAnalysisWorkerCredentialRecord.status == "active",
    ).with_for_update())
    if credential is None or WORKER_SCOPE_INPUT_READ not in (credential.scopes_json or []):
        raise AnalysisWorkerInputError("Worker 凭证缺少 analysis_input:read 权限")
    run = db.scalar(select(MuscleParameterAnalysisRunRecord).where(
        MuscleParameterAnalysisRunRecord.run_id == run_id,
    ).with_for_update())
    if run is None:
        raise AnalysisWorkerInputError("分析运行不存在")
    try:
        chain = read_analysis_run_event_chain(db, run_id=run_id)
    except AnalysisRunLifecycleError as exc:
        raise AnalysisWorkerInputError("分析运行生命周期事件链校验失败") from exc
    if not chain or chain[-1]["to_status"] != "running":
        raise AnalysisWorkerInputError("只有有效租约对应的 running 任务可读取输入")
    return run

def _authorize_owner_dataset(db: Session, run, manifest: dict):
    validation = db.scalar(select(MuscleParameterValidationRecord).where(
        MuscleParameterValidationRecord.validation_id == run.validation_id,
        MuscleParameterValidationRecord.entity_id == run.entity_id,
        MuscleParameterValidationRecord.dataset_id == manifest.get("dataset_id"),
        MuscleParameterValidationRecord.validator_user_id == run.owner_user_id,
    ))
    if validation is None or validation.status in {"revoked", "superseded"}:
        raise AnalysisWorkerInputError("分析验证记录已失效或不属于运行所有者")
    dataset = db.scalar(select(MuscleExperimentalDatasetRecord).where(
        MuscleExperimentalDatasetRecord.dataset_id == manifest.get("dataset_id"),
        MuscleExperimentalDatasetRecord.entity_id == run.entity_id,
        MuscleExperimentalDatasetRecord.owner_user_id == run.owner_user_id,
        MuscleExperimentalDatasetRecord.status.in_({"draft", "source_reviewed", "available"}),
    ))
    if dataset is None or dataset.status in {"restricted", "withdrawn"}:
        raise AnalysisWorkerInputError("数据集不存在、已受限或不属于运行所有者")
    protocol = db.scalar(select(MuscleExperimentProtocolRecord).where(
        MuscleExperimentProtocolRecord.protocol_id == manifest.get("protocol_id"),
        MuscleExperimentProtocolRecord.dataset_id == dataset.dataset_id,
        MuscleExperimentProtocolRecord.entity_id == run.entity_id,
        MuscleExperimentProtocolRecord.created_by_user_id == run.owner_user_id,
    ))
    if protocol is None or protocol.status in {"restricted", "withdrawn"}:
        raise AnalysisWorkerInputError("实验协议不存在、已受限或不属于运行所有者")
    return dataset

def read_worker_run_manifest(db: Session, *, run_id: str, worker_id: str, credential_id: str, lease_token: str) -> dict:
    run = _authorize(db, run_id=run_id, worker_id=worker_id, credential_id=credential_id, lease_token=lease_token)
    manifest = run.input_manifest_json
    verify_worker_manifest_integrity(manifest, run.input_manifest_sha256)
    if manifest.get("validation_id") != run.validation_id or manifest.get("entity_id") != run.entity_id:
        raise AnalysisWorkerInputError("清单与运行记录身份不一致")
    _authorize_owner_dataset(db, run, manifest)
    return {"run_id": run.run_id, "status": "running", "manifest_schema_version": run.manifest_schema_version,
        "input_manifest_sha256": run.input_manifest_sha256, "manifest": manifest,
        "input_limits": {"max_file_bytes": MAX_WORKER_INPUT_FILE_BYTES, "max_total_bytes": MAX_WORKER_INPUT_TOTAL_BYTES}}

def read_worker_run_input_file(db: Session, store: MuscleExperimentalDataFileStore, *, run_id: str, file_id: str,
    worker_id: str, credential_id: str, lease_token: str) -> tuple[MuscleExperimentalDataFileRecord, bytes]:
    run = _authorize(db, run_id=run_id, worker_id=worker_id, credential_id=credential_id, lease_token=lease_token)
    manifest = run.input_manifest_json
    verify_worker_manifest_integrity(manifest, run.input_manifest_sha256)
    matches = [item for item in manifest["files"] if isinstance(item, dict) and item.get("file_id") == file_id]
    if len(matches) != 1:
        raise AnalysisWorkerInputError("请求文件未被当前运行输入清单明确引用")
    item = matches[0]
    dataset = _authorize_owner_dataset(db, run, manifest)
    record = db.scalar(select(MuscleExperimentalDataFileRecord).where(
        MuscleExperimentalDataFileRecord.file_id == file_id,
        MuscleExperimentalDataFileRecord.dataset_id == dataset.dataset_id,
        MuscleExperimentalDataFileRecord.status == "active",
    ))
    if record is None:
        raise AnalysisWorkerInputError("输入文件不存在、已撤销或已受限")
    link = db.scalar(select(MuscleParameterValidationFileRecord).where(
        MuscleParameterValidationFileRecord.validation_id == run.validation_id,
        MuscleParameterValidationFileRecord.file_id == file_id,
        MuscleParameterValidationFileRecord.evidence_role == item.get("evidence_role"),
    ))
    if link is None:
        raise AnalysisWorkerInputError("输入文件未通过验证记录证据关联")
    if (item.get("file_role") != record.file_role or item.get("sha256") != record.sha256
        or item.get("byte_length") != record.byte_length
        or item.get("processing_code_commit") != record.processing_code_commit):
        raise AnalysisWorkerInputError("文件目录元数据与固定清单不一致")
    if record.byte_length > MAX_WORKER_INPUT_FILE_BYTES:
        raise AnalysisWorkerInputError("输入文件超过 100 MiB 限制")
    try:
        content = store.read_verified(record.storage_key, record.sha256, record.byte_length)
    except MuscleExperimentalDataFileError as exc:
        raise AnalysisWorkerInputError("输入文件回读或 SHA-256 校验失败") from exc
    return record, content
