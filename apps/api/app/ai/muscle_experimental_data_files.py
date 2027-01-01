"""肌肉实验数据文件内容寻址存储。

文件字节先以 SHA-256 内容寻址方式持久化，再登记不可变数据库目录。
数据库记录不保存文件内容；每次读取都会重新校验路径、长度和摘要。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    MuscleExperimentalDataFileRecord,
    MuscleExperimentalDatasetRecord,
)

MAX_DATA_FILE_BYTES = 100 * 1024 * 1024
MAX_PROCESSING_PARAMETERS_BYTES = 64 * 1024
_FILE_ROLES = {
    "raw_measurement", "protocol", "calibration", "metadata",
    "processed_derivative", "analysis_code",
}
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_GIT_COMMIT = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")


class MuscleExperimentalDataFileError(ValueError):
    """实验数据文件登记、存储或读取失败。"""


def _canonical_json(value: dict | None) -> bytes:
    if value is None:
        value = {}
    if not isinstance(value, dict):
        raise MuscleExperimentalDataFileError("处理参数必须是 JSON 对象")
    try:
        encoded = json.dumps(
            value, ensure_ascii=False, sort_keys=True,
            separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise MuscleExperimentalDataFileError("处理参数必须是有限且可序列化的 JSON") from exc
    if len(encoded) > MAX_PROCESSING_PARAMETERS_BYTES:
        raise MuscleExperimentalDataFileError("处理参数超过 64 KiB 限制")
    return encoded


def _safe_filename(value: str) -> str:
    if not isinstance(value, str):
        raise MuscleExperimentalDataFileError("文件名无效")
    if "/" in value or "\\" in value:
        raise MuscleExperimentalDataFileError("文件名不得包含路径分隔符")
    name = value.strip()
    if (
        not name or name in {".", ".."} or len(name) > 255
        or any(ord(char) < 32 or ord(char) == 127 for char in name)
    ):
        raise MuscleExperimentalDataFileError("文件名无效")
    return name


class MuscleExperimentalDataFileStore:
    """不可覆盖的 SHA-256 文件对象存储。"""

    def __init__(self, root: str | Path):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _destination(self, digest: str) -> Path:
        if not _SHA256.fullmatch(digest):
            raise MuscleExperimentalDataFileError("文件摘要格式无效")
        bucket = self.root / digest[:2]
        if bucket.is_symlink():
            raise MuscleExperimentalDataFileError("文件分片目录不得是符号链接")
        bucket.mkdir(parents=True, exist_ok=True)
        resolved_bucket = bucket.resolve()
        if self.root not in resolved_bucket.parents:
            raise MuscleExperimentalDataFileError("文件存储路径越界")
        return bucket / digest[2:]

    def put(self, content: bytes) -> tuple[str, str, int]:
        if not isinstance(content, bytes) or not content:
            raise MuscleExperimentalDataFileError("实验数据文件不能为空")
        if len(content) > MAX_DATA_FILE_BYTES:
            raise MuscleExperimentalDataFileError("实验数据文件超过 100 MiB 限制")
        digest = hashlib.sha256(content).hexdigest()
        destination = self._destination(digest)
        if destination.exists() or destination.is_symlink():
            if destination.is_symlink() or not destination.is_file():
                raise MuscleExperimentalDataFileError("内容寻址目标不是普通文件")
            existing = destination.read_bytes()
            if len(existing) != len(content) or hashlib.sha256(existing).hexdigest() != digest:
                raise MuscleExperimentalDataFileError("内容寻址对象摘要冲突或文件损坏")
            return digest, f"{digest[:2]}/{digest[2:]}", len(content)

        fd, temporary_name = tempfile.mkstemp(prefix=".muscle-data-", dir=destination.parent)
        temporary = Path(temporary_name)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temporary, destination)
            except FileExistsError:
                if destination.is_symlink() or not destination.is_file():
                    raise MuscleExperimentalDataFileError("并发写入的内容寻址目标不是普通文件")
                existing = destination.read_bytes()
                if len(existing) != len(content) or hashlib.sha256(existing).hexdigest() != digest:
                    raise MuscleExperimentalDataFileError("并发写入发现内容摘要冲突")
        finally:
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass
        return digest, f"{digest[:2]}/{digest[2:]}", len(content)


    def list_content_objects(self) -> list[dict]:
        """列出符合 SHA-256 布局的普通对象文件；只读扫描，不执行删除。"""
        objects = []
        try:
            buckets = list(os.scandir(self.root))
        except OSError as exc:
            raise MuscleExperimentalDataFileError("无法扫描内容寻址对象根目录") from exc
        for bucket in buckets:
            if not re.fullmatch(r"[0-9a-f]{2}", bucket.name):
                continue
            if bucket.is_symlink() or not bucket.is_dir(follow_symlinks=False):
                continue
            try:
                entries = list(os.scandir(bucket.path))
            except OSError as exc:
                raise MuscleExperimentalDataFileError("无法扫描内容寻址分片目录") from exc
            for entry in entries:
                if not re.fullmatch(r"[0-9a-f]{62}", entry.name):
                    continue
                if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                    continue
                try:
                    stat = entry.stat(follow_symlinks=False)
                except OSError as exc:
                    raise MuscleExperimentalDataFileError("无法读取内容寻址对象元数据") from exc
                objects.append({
                    "storage_key": f"{bucket.name}/{entry.name}",
                    "byte_length": stat.st_size,
                    "modified_at": datetime.fromtimestamp(stat.st_mtime, timezone.utc),
                })
        return sorted(objects, key=lambda item: item["storage_key"])

    def read_verified(self, storage_key: str, expected_sha256: str, expected_size: int) -> bytes:
        if not isinstance(expected_size, int) or expected_size <= 0 or expected_size > MAX_DATA_FILE_BYTES:
            raise MuscleExperimentalDataFileError("文件长度元数据无效")
        if not isinstance(storage_key, str) or not re.fullmatch(r"[0-9a-f]{2}/[0-9a-f]{62}", storage_key):
            raise MuscleExperimentalDataFileError("文件存储键格式无效")
        if not isinstance(expected_sha256, str) or not _SHA256.fullmatch(expected_sha256):
            raise MuscleExperimentalDataFileError("文件摘要格式无效")
        if storage_key != f"{expected_sha256[:2]}/{expected_sha256[2:]}":
            raise MuscleExperimentalDataFileError("文件存储键与摘要不匹配")
        path = self.root / storage_key
        if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
            raise MuscleExperimentalDataFileError("实验数据文件不存在或不是普通文件")
        resolved = path.resolve()
        if self.root not in resolved.parents:
            raise MuscleExperimentalDataFileError("实验数据文件解析路径越界")
        content = path.read_bytes()
        if len(content) != expected_size or hashlib.sha256(content).hexdigest() != expected_sha256:
            raise MuscleExperimentalDataFileError("实验数据文件长度或 SHA-256 校验失败")
        return content


def register_experimental_data_file(
    db: Session,
    store: MuscleExperimentalDataFileStore,
    *,
    dataset_id: str,
    uploader_user_id: str,
    original_filename: str,
    file_role: str,
    content: bytes,
    media_type: str | None = None,
    content_encoding: str | None = None,
    derived_from_file_id: str | None = None,
    processing_code_commit: str | None = None,
    processing_parameters: dict | None = None,
    now: datetime | None = None,
) -> MuscleExperimentalDataFileRecord:
    if not dataset_id or not uploader_user_id:
        raise MuscleExperimentalDataFileError("数据集与上传者标识不能为空")
    if not isinstance(file_role, str) or file_role not in _FILE_ROLES:
        raise MuscleExperimentalDataFileError("不支持的实验数据文件角色")
    filename = _safe_filename(original_filename)
    if media_type is not None and (
        not isinstance(media_type, str) or not media_type or len(media_type) > 255
        or "\r" in media_type or "\n" in media_type
    ):
        raise MuscleExperimentalDataFileError("媒体类型无效")
    if content_encoding is not None and (
        not isinstance(content_encoding, str) or not content_encoding
        or len(content_encoding) > 64 or "\r" in content_encoding or "\n" in content_encoding
    ):
        raise MuscleExperimentalDataFileError("内容编码无效")
    if processing_code_commit is not None and (
        not isinstance(processing_code_commit, str)
        or not _GIT_COMMIT.fullmatch(processing_code_commit)
    ):
        raise MuscleExperimentalDataFileError("处理代码提交摘要必须为 40 或 64 位十六进制")
    parameters_bytes = _canonical_json(processing_parameters)
    parameters = json.loads(parameters_bytes)

    dataset = db.scalar(
        select(MuscleExperimentalDatasetRecord)
        .where(
            MuscleExperimentalDatasetRecord.dataset_id == dataset_id,
            MuscleExperimentalDatasetRecord.owner_user_id == uploader_user_id,
        )
        .with_for_update()
    )
    if dataset is None:
        raise MuscleExperimentalDataFileError("数据集不存在或不属于当前用户")
    if dataset.status != "draft":
        raise MuscleExperimentalDataFileError("仅 draft 数据集允许新增实验文件")
    if derived_from_file_id is not None:
        parent = db.scalar(select(MuscleExperimentalDataFileRecord).where(
            MuscleExperimentalDataFileRecord.file_id == derived_from_file_id,
            MuscleExperimentalDataFileRecord.dataset_id == dataset_id,
            MuscleExperimentalDataFileRecord.status == "active",
        ))
        if parent is None:
            raise MuscleExperimentalDataFileError("派生来源文件不存在、已失效或不属于同一数据集")
    if file_role == "processed_derivative" and derived_from_file_id is None:
        raise MuscleExperimentalDataFileError("处理后派生文件必须绑定来源文件")
    if file_role != "processed_derivative" and derived_from_file_id is not None:
        raise MuscleExperimentalDataFileError("只有处理后派生文件可以声明派生来源")
    if file_role == "processed_derivative" and processing_code_commit is None:
        raise MuscleExperimentalDataFileError("处理后派生文件必须记录处理代码提交摘要")

    # Persist the object before creating its DB reference. A DB rollback can
    # leave an orphaned immutable blob, but never a dangling DB pointer.
    digest, storage_key, byte_length = store.put(content)
    record = MuscleExperimentalDataFileRecord(
        file_id=str(uuid4()),
        ingested_by_user_id=uploader_user_id,
        dataset_id=dataset_id,
        original_filename=filename,
        file_role=file_role,
        storage_key=storage_key,
        sha256=digest,
        byte_length=byte_length,
        media_type=media_type,
        content_encoding=content_encoding,
        derived_from_file_id=derived_from_file_id,
        processing_code_commit=processing_code_commit,
        processing_parameters_json=parameters,
        status="active",
        created_at=now or datetime.now(timezone.utc),
    )
    db.add(record)
    db.flush()
    return record


def read_active_experimental_data_file(
    db: Session,
    store: MuscleExperimentalDataFileStore,
    *,
    dataset_id: str,
    file_id: str,
    owner_user_id: str,
) -> tuple[MuscleExperimentalDataFileRecord, bytes]:
    dataset = db.scalar(select(MuscleExperimentalDatasetRecord).where(
        MuscleExperimentalDatasetRecord.dataset_id == dataset_id,
        MuscleExperimentalDatasetRecord.owner_user_id == owner_user_id,
        MuscleExperimentalDatasetRecord.status.in_({"draft", "source_reviewed", "available"}),
    ))
    if dataset is None:
        raise MuscleExperimentalDataFileError("数据集不存在、不属于当前用户或当前状态不可读取")
    record = db.scalar(select(MuscleExperimentalDataFileRecord).where(
        MuscleExperimentalDataFileRecord.file_id == file_id,
        MuscleExperimentalDataFileRecord.dataset_id == dataset_id,
        MuscleExperimentalDataFileRecord.status == "active",
    ))
    if record is None:
        raise MuscleExperimentalDataFileError("实验数据文件不存在、已限制或已撤销")
    content = store.read_verified(record.storage_key, record.sha256, record.byte_length)
    return record, content


def list_experimental_data_files(
    db: Session, *, dataset_id: str, owner_user_id: str,
) -> list[MuscleExperimentalDataFileRecord]:
    dataset = db.scalar(select(MuscleExperimentalDatasetRecord).where(
        MuscleExperimentalDatasetRecord.dataset_id == dataset_id,
        MuscleExperimentalDatasetRecord.owner_user_id == owner_user_id,
        MuscleExperimentalDatasetRecord.status.in_({"draft", "source_reviewed", "available"}),
    ))
    if dataset is None:
        raise MuscleExperimentalDataFileError("数据集不存在、不属于当前用户或当前状态不可读取")
    return list(db.scalars(
        select(MuscleExperimentalDataFileRecord)
        .where(MuscleExperimentalDataFileRecord.dataset_id == dataset_id)
        .order_by(MuscleExperimentalDataFileRecord.created_at.desc())
    ).all())
