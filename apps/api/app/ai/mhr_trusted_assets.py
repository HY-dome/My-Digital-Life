"""MHR trusted immutable asset storage.

Asset bytes are stored by SHA-256 under a controlled filesystem root. Database
rows are versioned metadata; they never contain caller-supplied trusted digests.
"""
from __future__ import annotations

import hashlib
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import LifeRecord, MhrTrustedAssetRecord

ASSET_KINDS = frozenset({"source_model", "reference_pose", "target_rig", "metadata"})
MAX_ASSET_BYTES = 100 * 1024 * 1024
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class MhrTrustedAssetError(ValueError):
    """Trusted asset registration or integrity verification failed."""


class MhrTrustedAssetStore:
    """Content-addressed, create-once blob store."""

    def __init__(self, root: str | Path):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path_for(self, digest: str) -> Path:
        if not _SHA256.fullmatch(digest):
            raise MhrTrustedAssetError("资产摘要格式无效")
        bucket = self.root / digest[:2]
        if bucket.is_symlink():
            raise MhrTrustedAssetError("资产分片目录不得是符号链接")
        bucket.mkdir(parents=True, exist_ok=True)
        resolved_bucket = bucket.resolve()
        if self.root not in resolved_bucket.parents:
            raise MhrTrustedAssetError("资产存储路径越界")
        return bucket / digest[2:]

    def put(self, content: bytes) -> tuple[str, str, int]:
        if not isinstance(content, bytes) or not content:
            raise MhrTrustedAssetError("资产内容必须是非空字节")
        if len(content) > MAX_ASSET_BYTES:
            raise MhrTrustedAssetError("资产超过 100 MiB 限制")
        digest = hashlib.sha256(content).hexdigest()
        destination = self._path_for(digest)
        if destination.exists() or destination.is_symlink():
            if destination.is_symlink() or not destination.is_file():
                raise MhrTrustedAssetError("内容寻址目标不是普通文件")
            existing = destination.read_bytes()
            if len(existing) != len(content) or hashlib.sha256(existing).hexdigest() != digest:
                raise MhrTrustedAssetError("内容寻址存储发生摘要冲突或文件损坏")
            return digest, f"{digest[:2]}/{digest[2:]}", len(content)

        fd, temporary_name = tempfile.mkstemp(prefix=".mhr-asset-", dir=destination.parent)
        temporary = Path(temporary_name)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                # hard-link is atomic and fails rather than replacing an existing digest.
                os.link(temporary, destination)
            except FileExistsError:
                if destination.is_symlink() or not destination.is_file():
                    raise MhrTrustedAssetError("内容寻址目标不是普通文件")
                existing = destination.read_bytes()
                if hashlib.sha256(existing).hexdigest() != digest or len(existing) != len(content):
                    raise MhrTrustedAssetError("并发写入发现资产摘要冲突")
        finally:
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass
        return digest, f"{digest[:2]}/{digest[2:]}", len(content)

    def read_verified(self, storage_key: str, expected_sha256: str, expected_size: int) -> bytes:
        if not isinstance(storage_key, str) or not re.fullmatch(r"[0-9a-f]{2}/[0-9a-f]{62}", storage_key):
            raise MhrTrustedAssetError("资产存储键格式无效")
        if not _SHA256.fullmatch(expected_sha256):
            raise MhrTrustedAssetError("资产摘要格式无效")
        if storage_key != f"{expected_sha256[:2]}/{expected_sha256[2:]}":
            raise MhrTrustedAssetError("资产存储键与摘要不匹配")
        path = self.root / storage_key
        if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
            raise MhrTrustedAssetError("可信资产文件不存在或不是普通文件")
        resolved = path.resolve()
        if self.root not in resolved.parents:
            raise MhrTrustedAssetError("资产文件解析路径越界")
        content = path.read_bytes()
        if len(content) != expected_size or hashlib.sha256(content).hexdigest() != expected_sha256:
            raise MhrTrustedAssetError("可信资产文件摘要或长度校验失败")
        return content


def register_trusted_asset(
    db: Session,
    store: MhrTrustedAssetStore,
    *,
    entity_id: str,
    uploader_user_id: str,
    asset_kind: str,
    content: bytes,
    media_type: str = "application/octet-stream",
    now: datetime | None = None,
) -> MhrTrustedAssetRecord:
    """Store bytes first, then register a new immutable Life-owned version.

    A failed DB transaction can leave an unreferenced content blob; it cannot
    create a database reference to bytes that were not durably written.
    """
    if asset_kind not in ASSET_KINDS:
        raise MhrTrustedAssetError("不支持的 MHR 资产类型")
    if not isinstance(media_type, str) or not media_type or len(media_type) > 128 or "\r" in media_type or "\n" in media_type:
        raise MhrTrustedAssetError("媒体类型无效")
    life = db.scalar(
        select(LifeRecord)
        .where(LifeRecord.entity_id == entity_id, LifeRecord.owner_user_id == uploader_user_id)
        .with_for_update()
    )
    if life is None:
        raise MhrTrustedAssetError("数字人实体不存在或不属于当前用户")
    digest, storage_key, byte_size = store.put(content)
    duplicate = db.scalar(
        select(MhrTrustedAssetRecord).where(
            MhrTrustedAssetRecord.entity_id == entity_id,
            MhrTrustedAssetRecord.asset_kind == asset_kind,
            MhrTrustedAssetRecord.sha256 == digest,
        )
    )
    if duplicate is not None:
        raise MhrTrustedAssetError("相同资产内容已登记；不可重复创建版本")
    revision = (db.scalar(
        select(func.max(MhrTrustedAssetRecord.revision)).where(
            MhrTrustedAssetRecord.entity_id == entity_id,
            MhrTrustedAssetRecord.asset_kind == asset_kind,
        )
    ) or 0) + 1
    db.query(MhrTrustedAssetRecord).filter(
        MhrTrustedAssetRecord.entity_id == entity_id,
        MhrTrustedAssetRecord.asset_kind == asset_kind,
        MhrTrustedAssetRecord.status == "active",
    ).update({"status": "superseded"}, synchronize_session="fetch")
    record = MhrTrustedAssetRecord(
        asset_id=str(uuid4()),
        entity_id=entity_id,
        asset_kind=asset_kind,
        revision=revision,
        sha256=digest,
        byte_size=byte_size,
        media_type=media_type,
        storage_key=storage_key,
        status="active",
        uploaded_by=uploader_user_id,
        created_at=now or datetime.now(timezone.utc),
    )
    db.add(record)
    db.flush()
    return record


def read_active_trusted_asset(
    db: Session,
    store: MhrTrustedAssetStore,
    *,
    asset_id: str,
    entity_id: str,
    asset_kind: str,
) -> tuple[MhrTrustedAssetRecord, bytes]:
    record = db.scalar(
        select(MhrTrustedAssetRecord).where(
            MhrTrustedAssetRecord.asset_id == asset_id,
            MhrTrustedAssetRecord.entity_id == entity_id,
            MhrTrustedAssetRecord.asset_kind == asset_kind,
            MhrTrustedAssetRecord.status == "active",
        )
    )
    if record is None:
        raise MhrTrustedAssetError("可信资产不存在、已替换或已撤销")
    content = store.read_verified(record.storage_key, record.sha256, record.byte_size)
    return record, content
