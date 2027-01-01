"""独立 MHR 审核凭证管理员认证；不复用 Runtime 管理员或 API 全局令牌。"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
from dataclasses import dataclass

_OPERATOR_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@-]{0,127}$")
_SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")


class MhrReviewCredentialAdminAuthError(ValueError):
    """凭证管理员密钥环或身份验证失败。"""


@dataclass(frozen=True)
class ReviewCredentialAdminKeyring:
    fingerprints: tuple[tuple[str, str], ...]


def parse_review_credential_admin_keyring_json(raw: str) -> ReviewCredentialAdminKeyring:
    if not isinstance(raw, str) or not raw or len(raw) > 16_384:
        raise MhrReviewCredentialAdminAuthError("MHR 凭证管理员密钥环为空或超出长度限制")
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise MhrReviewCredentialAdminAuthError("MHR 凭证管理员密钥环不是有效 JSON") from exc
    if not isinstance(parsed, list) or not 1 <= len(parsed) <= 32:
        raise MhrReviewCredentialAdminAuthError("密钥环必须包含 1 至 32 个操作员")
    entries: list[tuple[str, str]] = []
    operator_ids: set[str] = set()
    fingerprints: set[str] = set()
    for item in parsed:
        if not isinstance(item, dict) or set(item) != {"operator_id", "token_sha256"}:
            raise MhrReviewCredentialAdminAuthError("每个条目只能包含 operator_id 和 token_sha256")
        operator_id, fingerprint = item["operator_id"], item["token_sha256"]
        if not isinstance(operator_id, str) or not _OPERATOR_ID.fullmatch(operator_id):
            raise MhrReviewCredentialAdminAuthError("operator_id 格式不合法")
        if not isinstance(fingerprint, str) or not _SHA256_HEX.fullmatch(fingerprint):
            raise MhrReviewCredentialAdminAuthError("token_sha256 必须是小写 SHA-256 摘要")
        if operator_id in operator_ids or fingerprint in fingerprints:
            raise MhrReviewCredentialAdminAuthError("operator_id 和令牌指纹不得重复")
        operator_ids.add(operator_id)
        fingerprints.add(fingerprint)
        entries.append((operator_id, fingerprint))
    return ReviewCredentialAdminKeyring(fingerprints=tuple(entries))


def authenticate_review_credential_admin_token(
    token: str, keyring: ReviewCredentialAdminKeyring,
) -> str:
    if not isinstance(token, str) or not 32 <= len(token.encode("utf-8")) <= 4096:
        raise MhrReviewCredentialAdminAuthError("MHR 凭证管理员令牌无效")
    supplied = hashlib.sha256(token.encode("utf-8")).hexdigest()
    matched: str | None = None
    for operator_id, expected in keyring.fingerprints:
        if secrets.compare_digest(supplied, expected):
            matched = operator_id
    if matched is None:
        raise MhrReviewCredentialAdminAuthError("MHR 凭证管理员令牌无效")
    return matched


def authenticate_review_credential_admin_authorization(
    authorization: str, keyring: ReviewCredentialAdminKeyring,
) -> str:
    if not isinstance(authorization, str):
        raise MhrReviewCredentialAdminAuthError("需要独立的凭证管理员 Bearer 令牌")
    scheme, separator, token = authorization.partition(" ")
    if not separator or scheme.lower() != "bearer" or not token or " " in token:
        raise MhrReviewCredentialAdminAuthError("需要独立的凭证管理员 Bearer 令牌")
    return authenticate_review_credential_admin_token(token, keyring)
