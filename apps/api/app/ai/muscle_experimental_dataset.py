"""肌肉实验数据集来源登记服务。

本模块只登记来源与可追溯元数据，不判断实验结果是否具有生物力学有效性。
清单摘要由服务端根据规范化 JSON 重新计算，不接受调用方提交摘要。
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from urllib.parse import urlsplit
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import LifeRecord, MuscleExperimentalDatasetRecord, UserRecord


MAX_MANIFEST_BYTES = 1024 * 1024


class MuscleExperimentalDatasetError(ValueError):
    """实验数据集登记或读取失败。"""


def canonical_manifest_bytes(value: dict) -> bytes:
    if not isinstance(value, dict):
        raise MuscleExperimentalDatasetError("来源清单必须是 JSON 对象")
    try:
        encoded = json.dumps(
            value, ensure_ascii=False, sort_keys=True,
            separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise MuscleExperimentalDatasetError("来源清单必须是有限且可序列化的 JSON") from exc
    if not encoded or len(encoded) > MAX_MANIFEST_BYTES:
        raise MuscleExperimentalDatasetError("来源清单不能为空或超过 1 MiB")
    return encoded


def _require_https_url(value: str, field: str, *, optional: bool = False) -> str | None:
    if value is None and optional:
        return None
    if not isinstance(value, str) or not value or len(value) > 2048:
        raise MuscleExperimentalDatasetError(f"{field}无效")
    try:
        parsed = urlsplit(value)
        valid = (
            parsed.scheme == "https" and bool(parsed.hostname)
            and parsed.username is None and parsed.password is None
            and not any(ord(char) < 32 for char in value)
        )
    except ValueError:
        valid = False
    if not valid:
        raise MuscleExperimentalDatasetError(f"{field}必须是有效 HTTPS URL")
    return value


def _string_list(values: list[str], field: str, *, maximum: int, item_maximum: int = 256) -> list[str]:
    if not isinstance(values, list) or not values or len(values) > maximum:
        raise MuscleExperimentalDatasetError(f"{field}数量无效")
    cleaned: list[str] = []
    for value in values:
        if not isinstance(value, str):
            raise MuscleExperimentalDatasetError(f"{field}必须由文本组成")
        item = value.strip()
        if not item or len(item) > item_maximum or any(ord(char) < 32 for char in item):
            raise MuscleExperimentalDatasetError(f"{field}包含无效条目")
        cleaned.append(item)
    if len(set(cleaned)) != len(cleaned):
        raise MuscleExperimentalDatasetError(f"{field}不能包含重复条目")
    return cleaned


def register_experimental_dataset(
    db: Session,
    *,
    entity_id: str,
    owner_user_id: str,
    source_title: str,
    source_authors: list[str],
    source_url: str,
    source_version: str,
    license_identifier: str,
    dataset_scope: str,
    target_muscles: list[str],
    measurement_modalities: list[str],
    source_manifest: dict,
    source_doi: str | None = None,
    published_at: datetime | None = None,
    license_url: str | None = None,
    ethics_statement: str | None = None,
    consent_statement: str | None = None,
    now: datetime | None = None,
) -> MuscleExperimentalDatasetRecord:
    """登记一个初始为 draft 的数据集，并由服务端计算来源清单摘要。"""
    if not entity_id or not owner_user_id:
        raise MuscleExperimentalDatasetError("Life 与所有者标识不能为空")
    life = db.scalar(
        select(LifeRecord).where(
            LifeRecord.entity_id == entity_id,
            LifeRecord.owner_user_id == owner_user_id,
        ).with_for_update()
    )
    user = db.get(UserRecord, owner_user_id)
    if life is None or user is None or not user.is_active:
        raise MuscleExperimentalDatasetError("数字人不存在、所有权不匹配或用户已停用")
    if not isinstance(source_title, str) or not source_title.strip() or len(source_title.strip()) > 512:
        raise MuscleExperimentalDatasetError("来源标题无效")
    if not isinstance(source_version, str) or not source_version.strip() or len(source_version.strip()) > 128:
        raise MuscleExperimentalDatasetError("来源版本不能为空")
    if not isinstance(license_identifier, str) or not license_identifier.strip() or len(license_identifier.strip()) > 128:
        raise MuscleExperimentalDatasetError("许可证标识不能为空")
    if not isinstance(dataset_scope, str) or not dataset_scope.strip() or len(dataset_scope.strip()) > 10000:
        raise MuscleExperimentalDatasetError("数据集适用范围无效")
    source_url = _require_https_url(source_url, "来源 URL")
    license_url = _require_https_url(license_url, "许可证 URL", optional=True)
    if source_doi is not None:
        if not isinstance(source_doi, str) or len(source_doi) > 256 or not source_doi.strip():
            raise MuscleExperimentalDatasetError("DOI 无效")
        source_doi = source_doi.strip()
    if published_at is not None and (published_at.tzinfo is None or published_at.utcoffset() is None):
        raise MuscleExperimentalDatasetError("published_at 必须包含时区")
    if ethics_statement is not None and len(ethics_statement) > 10000:
        raise MuscleExperimentalDatasetError("伦理说明过长")
    if consent_statement is not None and len(consent_statement) > 10000:
        raise MuscleExperimentalDatasetError("知情同意说明过长")

    authors = _string_list(source_authors, "作者列表", maximum=100)
    muscles = _string_list(target_muscles, "目标肌肉列表", maximum=256)
    modalities = _string_list(measurement_modalities, "测量模态列表", maximum=64)
    manifest_bytes = canonical_manifest_bytes(source_manifest)
    # Bind the digest to source identity and declared scope, not only the free-form manifest.
    digest_payload = {
        "source_title": source_title.strip(),
        "source_authors": authors,
        "source_doi": source_doi,
        "source_url": source_url,
        "source_version": source_version.strip(),
        "license_identifier": license_identifier.strip(),
        "dataset_scope": dataset_scope.strip(),
        "target_muscles": muscles,
        "measurement_modalities": modalities,
        "source_manifest": json.loads(manifest_bytes),
    }
    digest = hashlib.sha256(canonical_manifest_bytes(digest_payload)).hexdigest()
    timestamp = now or datetime.now(timezone.utc)
    record = MuscleExperimentalDatasetRecord(
        dataset_id=str(uuid4()),
        entity_id=entity_id,
        owner_user_id=owner_user_id,
        source_title=source_title.strip(),
        source_authors=authors,
        source_doi=source_doi,
        source_url=source_url,
        source_version=source_version.strip(),
        published_at=published_at,
        retrieved_at=timestamp,
        license_identifier=license_identifier.strip(),
        license_url=license_url,
        license_review_status="pending",
        ethics_statement=ethics_statement,
        consent_statement=consent_statement,
        privacy_review_status="pending",
        dataset_scope=dataset_scope.strip(),
        target_muscles=muscles,
        measurement_modalities=modalities,
        source_manifest_json=digest_payload,
        manifest_sha256=digest,
        status="draft",
        created_at=timestamp,
        updated_at=timestamp,
    )
    db.add(record)
    db.flush()
    return record


def list_owned_experimental_datasets(
    db: Session, *, entity_id: str, owner_user_id: str
) -> list[MuscleExperimentalDatasetRecord]:
    life = db.scalar(select(LifeRecord).where(
        LifeRecord.entity_id == entity_id,
        LifeRecord.owner_user_id == owner_user_id,
    ))
    if life is None:
        raise MuscleExperimentalDatasetError("数字人不存在或不属于当前用户")
    return list(db.scalars(
        select(MuscleExperimentalDatasetRecord)
        .where(
            MuscleExperimentalDatasetRecord.entity_id == entity_id,
            MuscleExperimentalDatasetRecord.owner_user_id == owner_user_id,
        )
        .order_by(MuscleExperimentalDatasetRecord.created_at.desc())
    ).all())
