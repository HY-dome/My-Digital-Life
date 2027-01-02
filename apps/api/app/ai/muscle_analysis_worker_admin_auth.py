"""独立分析 Worker 管理员认证；只保存外部部署令牌的 SHA-256 指纹。"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
from dataclasses import dataclass


_OPERATOR_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@-]{0,127}$")
_SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")


class AnalysisWorkerAdminAuthError(ValueError):
    """分析 Worker 管理员密钥环或令牌无效。"""


@dataclass(frozen=True)
class AnalysisWorkerAdminKeyring:
    fingerprints: tuple[tuple[str, str], ...]


def _reject_duplicate_json_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("管理员密钥配置包含重复字段")
        result[key] = value
    return result


def parse_analysis_worker_admin_keyring_json(raw: str) -> AnalysisWorkerAdminKeyring:
    if not isinstance(raw, str) or not raw or len(raw) > 16_384:
        raise AnalysisWorkerAdminAuthError("分析 Worker 管理员密钥配置为空或超出长度限制")
    try:
        parsed = json.loads(raw, object_pairs_hook=_reject_duplicate_json_keys)
    except (TypeError, ValueError) as exc:
        raise AnalysisWorkerAdminAuthError("分析 Worker 管理员密钥配置不是有效 JSON") from exc
    if not isinstance(parsed, list) or not 1 <= len(parsed) <= 32:
        raise AnalysisWorkerAdminAuthError("分析 Worker 管理员密钥配置必须包含 1 至 32 个操作员")
    entries: list[tuple[str, str]] = []
    operator_ids: set[str] = set()
    fingerprints: set[str] = set()
    for item in parsed:
        if not isinstance(item, dict) or set(item) != {"operator_id", "token_sha256"}:
            raise AnalysisWorkerAdminAuthError("每个管理员条目只能包含 operator_id 和 token_sha256")
        operator_id = item["operator_id"]
        fingerprint = item["token_sha256"]
        if not isinstance(operator_id, str) or not _OPERATOR_ID.fullmatch(operator_id):
            raise AnalysisWorkerAdminAuthError("管理员 operator_id 格式不合法")
        if not isinstance(fingerprint, str) or not _SHA256_HEX.fullmatch(fingerprint):
            raise AnalysisWorkerAdminAuthError("管理员 token_sha256 必须是小写 SHA-256 十六进制摘要")
        if operator_id in operator_ids or fingerprint in fingerprints:
            raise AnalysisWorkerAdminAuthError("管理员 operator_id 和令牌指纹不得重复")
        operator_ids.add(operator_id)
        fingerprints.add(fingerprint)
        entries.append((operator_id, fingerprint))
    return AnalysisWorkerAdminKeyring(fingerprints=tuple(entries))


def authenticate_analysis_worker_admin_token(token: str, keyring: AnalysisWorkerAdminKeyring) -> str:
    if not isinstance(token, str):
        raise AnalysisWorkerAdminAuthError("分析 Worker 管理员令牌无效")
    try:
        token_bytes = token.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise AnalysisWorkerAdminAuthError("分析 Worker 管理员令牌无效") from exc
    if not 32 <= len(token_bytes) <= 4096:
        raise AnalysisWorkerAdminAuthError("分析 Worker 管理员令牌无效")
    supplied = hashlib.sha256(token_bytes).hexdigest()
    matched_operator: str | None = None
    for operator_id, expected in keyring.fingerprints:
        if secrets.compare_digest(supplied, expected):
            matched_operator = operator_id
    if matched_operator is None:
        raise AnalysisWorkerAdminAuthError("分析 Worker 管理员令牌无效")
    return matched_operator


def authenticate_analysis_worker_admin_authorization(
    authorization: str, keyring: AnalysisWorkerAdminKeyring,
) -> str:
    if not isinstance(authorization, str):
        raise AnalysisWorkerAdminAuthError("需要独立的分析 Worker 管理员 Bearer 令牌")
    scheme, separator, token = authorization.partition(" ")
    if not separator or scheme.lower() != "bearer" or not token or " " in token:
        raise AnalysisWorkerAdminAuthError("需要独立的分析 Worker 管理员 Bearer 令牌")
    return authenticate_analysis_worker_admin_token(token, keyring)
