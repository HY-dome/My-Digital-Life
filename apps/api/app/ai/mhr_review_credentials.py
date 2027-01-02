"""MHR mapping review credential signing and verification."""
from __future__ import annotations
import base64, binascii, hashlib, hmac, json, re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Mapping
from uuid import uuid4
from sqlalchemy import select
from sqlalchemy.orm import Session
from ..models import MhrMappingReviewRecord, MhrReviewCredentialRecord

_KEY_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
_DOMAIN = b"MDL-MHR-MAPPING-REVIEW-CREDENTIAL-V1\n"
DEFAULT_TTL = timedelta(days=30)

class MhrReviewCredentialError(ValueError):
    """Credential configuration, signing, or verification failed."""

@dataclass(frozen=True)
class MhrReviewCredentialKeyring:
    active_key_id: str
    keys: Mapping[str, bytes]

    @classmethod
    def from_json(cls, raw: str) -> "MhrReviewCredentialKeyring":
        if not isinstance(raw, str) or not raw.strip():
            raise MhrReviewCredentialError("MHR review credential signing key is not configured")
        try:
            value = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise MhrReviewCredentialError("Credential keyring is not valid JSON") from exc
        if not isinstance(value, dict) or set(value) != {"active_key_id", "keys"}:
            raise MhrReviewCredentialError("Keyring must contain active_key_id and keys")
        active, entries = value["active_key_id"], value["keys"]
        if not isinstance(active, str) or not _KEY_ID.fullmatch(active):
            raise MhrReviewCredentialError("active_key_id is invalid")
        if not isinstance(entries, list) or not 1 <= len(entries) <= 8:
            raise MhrReviewCredentialError("keys must contain 1 to 8 entries")
        parsed = {}
        for index, entry in enumerate(entries):
            if not isinstance(entry, dict) or set(entry) != {"key_id", "secret_base64"}:
                raise MhrReviewCredentialError(f"Key entry {index} has invalid fields")
            key_id, encoded = entry["key_id"], entry["secret_base64"]
            if not isinstance(key_id, str) or not _KEY_ID.fullmatch(key_id) or key_id in parsed or not isinstance(encoded, str) or not encoded:
                raise MhrReviewCredentialError(f"Key entry {index} is invalid or duplicated")
            try:
                secret = base64.b64decode(encoded.encode("ascii"), validate=True)
            except (UnicodeEncodeError, binascii.Error, ValueError) as exc:
                raise MhrReviewCredentialError(f"Key entry {index} has invalid Base64") from exc
            if len(secret) < 32:
                raise MhrReviewCredentialError("Review credential HMAC keys must be at least 32 bytes")
            parsed[key_id] = secret
        if active not in parsed:
            raise MhrReviewCredentialError("active_key_id is not present in keys")
        return cls(active_key_id=active, keys=parsed)

def canonical_payload(payload: dict) -> str:
    try:
        return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise MhrReviewCredentialError("Credential payload cannot be canonicalized") from exc

def _signature(secret: bytes, payload_json: str) -> str:
    digest = hmac.new(secret, _DOMAIN + payload_json.encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")

def issue_review_credential(db: Session, *, review: MhrMappingReviewRecord,
                            verified_assets: dict[str, object],
                            keyring: MhrReviewCredentialKeyring,
                            now: datetime | None = None,
                            ttl: timedelta = DEFAULT_TTL) -> MhrReviewCredentialRecord:
    if review.decision != "approved":
        raise MhrReviewCredentialError("Only approved mapping reviews can receive credentials")
    if not isinstance(ttl, timedelta) or ttl <= timedelta(0) or ttl > timedelta(days=90):
        raise MhrReviewCredentialError("Credential TTL must be greater than zero and at most 90 days")
    if db.scalar(select(MhrReviewCredentialRecord).where(
        MhrReviewCredentialRecord.review_id == review.review_id,
        MhrReviewCredentialRecord.status == "active",
    )):
        raise MhrReviewCredentialError("An active credential already exists for this review; revoke it before reissuing")
    issued = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    expires = issued + ttl
    assets = {kind: {"asset_id": record.asset_id, "sha256": record.sha256, "revision": record.revision}
              for kind, record in verified_assets.items()}
    if set(assets) != {"source_model", "reference_pose", "target_rig", "metadata"}:
        raise MhrReviewCredentialError("Credential must bind all four trusted asset kinds")
    credential_id = str(uuid4())
    payload = {
        "credential_version": 1, "credential_id": credential_id,
        "review_id": review.review_id, "entity_id": review.entity_id,
        "model_family": review.model_family, "document_revision": review.document_revision,
        "mapping_document_sha256": review.mapping_document_sha256, "decision": "approved",
        "asset_bindings": assets, "issued_at": issued.isoformat().replace("+00:00", "Z"),
        "expires_at": expires.isoformat().replace("+00:00", "Z"), "key_id": keyring.active_key_id,
    }
    raw = canonical_payload(payload)
    record = MhrReviewCredentialRecord(
        credential_id=credential_id, review_id=review.review_id, entity_id=review.entity_id,
        key_id=keyring.active_key_id, payload_json=raw,
        signature=_signature(keyring.keys[keyring.active_key_id], raw),
        status="active", issued_at=issued, expires_at=expires,
    )
    db.add(record)
    db.flush()
    return record

def verify_review_credential(credential: MhrReviewCredentialRecord,
                             keyring: MhrReviewCredentialKeyring,
                             *, now: datetime | None = None) -> dict:
    if credential.status != "active":
        raise MhrReviewCredentialError("Credential is revoked or inactive")
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    expires = credential.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if current >= expires:
        raise MhrReviewCredentialError("Credential has expired")
    secret = keyring.keys.get(credential.key_id)
    if secret is None:
        raise MhrReviewCredentialError("Credential verification key is unavailable")
    try:
        payload = json.loads(credential.payload_json)
    except (json.JSONDecodeError, TypeError) as exc:
        raise MhrReviewCredentialError("Credential payload is corrupted") from exc
    if not isinstance(payload, dict) or canonical_payload(payload) != credential.payload_json:
        raise MhrReviewCredentialError("Credential payload is not canonical JSON")
    expected = _signature(secret, credential.payload_json)
    if not isinstance(credential.signature, str) or not hmac.compare_digest(expected, credential.signature):
        raise MhrReviewCredentialError("Credential signature is invalid")

    def payload_time(field: str) -> datetime:
        raw = payload.get(field)
        if not isinstance(raw, str):
            raise MhrReviewCredentialError(f"Credential {field} is missing")
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError as exc:
            raise MhrReviewCredentialError(f"Credential {field} is invalid") from exc
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise MhrReviewCredentialError(f"Credential {field} must include a timezone")
        return parsed.astimezone(timezone.utc)

    issued = credential.issued_at
    expires = credential.expires_at
    if issued.tzinfo is None:
        issued = issued.replace(tzinfo=timezone.utc)
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if payload_time("issued_at") != issued.astimezone(timezone.utc):
        raise MhrReviewCredentialError("Credential issue time does not match its signed payload")
    if payload_time("expires_at") != expires.astimezone(timezone.utc):
        raise MhrReviewCredentialError("Credential expiry time does not match its signed payload")

    bindings = payload.get("asset_bindings")
    expected_kinds = {"source_model", "reference_pose", "target_rig", "metadata"}
    if not isinstance(bindings, dict) or set(bindings) != expected_kinds:
        raise MhrReviewCredentialError("Credential does not bind all four trusted asset kinds")
    for kind, binding in bindings.items():
        if (not isinstance(binding, dict)
            or not isinstance(binding.get("asset_id"), str) or not binding["asset_id"]
            or not isinstance(binding.get("sha256"), str)
            or re.fullmatch(r"[0-9a-f]{64}", binding["sha256"]) is None
            or not isinstance(binding.get("revision"), int) or isinstance(binding.get("revision"), bool)
            or binding["revision"] < 1):
            raise MhrReviewCredentialError(f"Credential asset binding for {kind} is invalid")
    if (payload.get("credential_id") != credential.credential_id
        or payload.get("review_id") != credential.review_id
        or payload.get("entity_id") != credential.entity_id
        or payload.get("key_id") != credential.key_id
        or payload.get("decision") != "approved"
        or payload.get("credential_version") != 1
        or not isinstance(payload.get("model_family"), str) or not payload["model_family"]
        or not isinstance(payload.get("document_revision"), int)
        or isinstance(payload.get("document_revision"), bool) or payload["document_revision"] < 1
        or re.fullmatch(r"[0-9a-f]{64}", payload.get("mapping_document_sha256", "")) is None):
        raise MhrReviewCredentialError("Credential payload does not match its database record")
    return payload


def revoke_review_credential(
    db: Session, *, credential_id: str, reason: str,
    now: datetime | None = None,
) -> MhrReviewCredentialRecord:
    """撤销凭证；签名载荷保持不可变，撤销只更新状态字段。"""
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 2000:
        raise MhrReviewCredentialError("Credential revocation reason is required and must not exceed 2000 characters")
    credential = db.scalar(select(MhrReviewCredentialRecord).where(
        MhrReviewCredentialRecord.credential_id == credential_id
    ).with_for_update())
    if credential is None:
        raise MhrReviewCredentialError("Credential does not exist")
    if credential.status != "active":
        raise MhrReviewCredentialError("Credential is already revoked or inactive")
    revoked_at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    credential.status = "revoked"
    credential.revoked_at = revoked_at
    credential.revocation_reason = reason.strip()
    db.flush()
    return credential
