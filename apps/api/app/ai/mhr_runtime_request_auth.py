"""MHR Runtime 请求认证协议纯函数。

本模块仅提供协议规范化、密钥配置解析与 HMAC 验证原语。
当前未接入 API 路由、数据库 nonce 消费或 Runtime 客户端。
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import time
from dataclasses import dataclass
from typing import Mapping


_PROTOCOL_VERSION = "MDL-MHR-RUNTIME-REQUEST-V1"
_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_HEX_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_TIMESTAMP_PATTERN = re.compile(r"^(0|[1-9][0-9]{0,11})$")
_NONCE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{22,128}$")
_SIGNATURE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{43}$")
_MIN_SECRET_BYTES = 32
_SIGNATURE_BYTES = hashlib.sha256().digest_size


class MhrRuntimeAuthConfigError(ValueError):
    """Runtime HMAC 密钥配置不合法。"""


class MhrRuntimeRequestAuthError(ValueError):
    """Runtime 请求字段或时间窗口不合法。"""


@dataclass(frozen=True)
class RuntimeHmacKey:
    runtime_id: str
    key_id: str
    secret: bytes


def _validate_identifier(value: str, field_name: str) -> str:
    if not isinstance(value, str) or not _ID_PATTERN.fullmatch(value):
        raise MhrRuntimeRequestAuthError(f"{field_name} 格式不合法")
    return value


def encode_base64url(raw: bytes) -> str:
    """Base64URL 编码并移除填充符。"""
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_base64url(value: str, *, field_name: str) -> bytes:
    if not isinstance(value, str) or not _NONCE_PATTERN.fullmatch(value):
        raise MhrRuntimeRequestAuthError(f"{field_name} 必须是无填充 Base64URL 字符串")
    padding = "=" * ((4 - len(value) % 4) % 4)
    try:
        decoded = base64.b64decode(
            (value + padding).encode("ascii"), altchars=b"-_", validate=True
        )
    except (binascii.Error, ValueError) as exc:
        raise MhrRuntimeRequestAuthError(f"{field_name} Base64URL 编码无效") from exc
    if encode_base64url(decoded) != value:
        raise MhrRuntimeRequestAuthError(f"{field_name} Base64URL 编码非规范形式")
    return decoded


def validate_nonce(nonce: str) -> bytes:
    """验证 nonce 至少含 128 bit 随机熵的编码长度；熵质量由调用方生成保证。"""
    decoded = _decode_base64url(nonce, field_name="nonce")
    if len(decoded) < 16:
        raise MhrRuntimeRequestAuthError("nonce 解码后至少需要 16 字节")
    return decoded


def parse_timestamp(timestamp: str) -> int:
    if not isinstance(timestamp, str) or not _TIMESTAMP_PATTERN.fullmatch(timestamp):
        raise MhrRuntimeRequestAuthError("timestamp 必须是规范的 Unix 秒十进制整数")
    return int(timestamp)


def validate_timestamp_window(
    timestamp: str, *, now: int | float | None = None, max_skew_seconds: int = 60
) -> int:
    parsed = parse_timestamp(timestamp)
    if isinstance(max_skew_seconds, bool) or not isinstance(max_skew_seconds, int) or max_skew_seconds < 0:
        raise MhrRuntimeRequestAuthError("max_skew_seconds 必须是非负整数")
    current = int(time.time() if now is None else now)
    if abs(current - parsed) > max_skew_seconds:
        raise MhrRuntimeRequestAuthError("Runtime 请求时间戳超出允许窗口")
    return parsed


def build_canonical_message(
    *,
    method: str,
    canonical_path: str,
    body_sha256: str,
    timestamp: str,
    nonce: str,
    runtime_id: str,
    key_id: str,
) -> bytes:
    if not isinstance(method, str) or not re.fullmatch(r"[A-Z]{3,16}", method):
        raise MhrRuntimeRequestAuthError("method 必须是大写 HTTP 方法")
    if (
        not isinstance(canonical_path, str)
        or not canonical_path.startswith("/")
        or "?" in canonical_path
        or "#" in canonical_path
        or any(char in canonical_path for char in "\r\n")
        or canonical_path.startswith("//")
    ):
        raise MhrRuntimeRequestAuthError("canonical_path 必须是无 query 的规范绝对路径")
    if not isinstance(body_sha256, str) or not _HEX_SHA256_PATTERN.fullmatch(body_sha256):
        raise MhrRuntimeRequestAuthError("body_sha256 必须是小写 SHA-256 十六进制摘要")
    parse_timestamp(timestamp)
    validate_nonce(nonce)
    _validate_identifier(runtime_id, "runtime_id")
    _validate_identifier(key_id, "key_id")
    fields = (
        _PROTOCOL_VERSION,
        method,
        canonical_path,
        body_sha256,
        timestamp,
        nonce,
        runtime_id,
        key_id,
    )
    return "\n".join(fields).encode("utf-8")


def sign_request(secret: bytes, **request_fields: str) -> str:
    if not isinstance(secret, bytes) or len(secret) < _MIN_SECRET_BYTES:
        raise MhrRuntimeRequestAuthError("HMAC 密钥至少需要 32 字节")
    message = build_canonical_message(**request_fields)
    digest = hmac.new(secret, message, hashlib.sha256).digest()
    return encode_base64url(digest)


def verify_request_signature(
    *,
    secret: bytes,
    signature: str,
    now: int | float | None = None,
    max_skew_seconds: int = 60,
    **request_fields: str,
) -> bool:
    """验证签名；字段/时间格式异常抛错，签名不匹配返回 False。"""
    if not isinstance(secret, bytes) or len(secret) < _MIN_SECRET_BYTES:
        raise MhrRuntimeRequestAuthError("HMAC 密钥至少需要 32 字节")
    validate_timestamp_window(
        request_fields.get("timestamp"), now=now, max_skew_seconds=max_skew_seconds
    )
    expected = sign_request(secret, **request_fields)
    if not isinstance(signature, str) or not _SIGNATURE_PATTERN.fullmatch(signature):
        raise MhrRuntimeRequestAuthError("signature 必须是规范的 32 字节 Base64URL 编码")
    try:
        supplied_bytes = base64.b64decode(
            (signature + "=").encode("ascii"), altchars=b"-_", validate=True
        )
    except (binascii.Error, ValueError) as exc:
        raise MhrRuntimeRequestAuthError("signature Base64URL 编码无效") from exc
    if len(supplied_bytes) != _SIGNATURE_BYTES or encode_base64url(supplied_bytes) != signature:
        raise MhrRuntimeRequestAuthError("signature 长度或编码不合法")
    expected_bytes = base64.urlsafe_b64decode(expected + "=")
    return hmac.compare_digest(expected_bytes, supplied_bytes)


def parse_keyring_json(raw: str) -> Mapping[tuple[str, str], RuntimeHmacKey]:
    """解析 MHR_RUNTIME_HMAC_KEYRING_JSON。

    格式为 JSON 数组，每项含 runtime_id、key_id、secret_base64。
    secret_base64 使用标准 Base64，解码后至少 32 字节。
    """
    if not isinstance(raw, str) or not raw.strip():
        raise MhrRuntimeAuthConfigError("Runtime HMAC keyring 配置缺失")
    try:
        entries = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise MhrRuntimeAuthConfigError("Runtime HMAC keyring 必须是有效 JSON") from exc
    if not isinstance(entries, list) or not entries:
        raise MhrRuntimeAuthConfigError("Runtime HMAC keyring 必须是非空数组")
    result: dict[tuple[str, str], RuntimeHmacKey] = {}
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or set(entry) != {"runtime_id", "key_id", "secret_base64"}:
            raise MhrRuntimeAuthConfigError(f"keyring 第 {index} 项字段不符合规范")
        runtime_id = entry["runtime_id"]
        key_id = entry["key_id"]
        secret_text = entry["secret_base64"]
        if not isinstance(runtime_id, str) or not _ID_PATTERN.fullmatch(runtime_id):
            raise MhrRuntimeAuthConfigError(f"keyring 第 {index} 项 runtime_id 无效")
        if not isinstance(key_id, str) or not _ID_PATTERN.fullmatch(key_id):
            raise MhrRuntimeAuthConfigError(f"keyring 第 {index} 项 key_id 无效")
        if not isinstance(secret_text, str) or not secret_text:
            raise MhrRuntimeAuthConfigError(f"keyring 第 {index} 项 secret_base64 无效")
        try:
            secret = base64.b64decode(secret_text.encode("ascii"), validate=True)
        except (UnicodeEncodeError, binascii.Error, ValueError) as exc:
            raise MhrRuntimeAuthConfigError(f"keyring 第 {index} 项密钥 Base64 无效") from exc
        if len(secret) < _MIN_SECRET_BYTES:
            raise MhrRuntimeAuthConfigError(f"keyring 第 {index} 项密钥少于 32 字节")
        key = (runtime_id, key_id)
        if key in result:
            raise MhrRuntimeAuthConfigError("keyring 存在重复 runtime_id/key_id")
        result[key] = RuntimeHmacKey(runtime_id, key_id, secret)
    return result
