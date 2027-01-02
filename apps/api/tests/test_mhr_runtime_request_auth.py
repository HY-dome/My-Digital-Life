import base64
import json

import pytest

from app.ai.mhr_runtime_request_auth import (
    MhrRuntimeAuthConfigError,
    MhrRuntimeRequestAuthError,
    build_canonical_message,
    encode_base64url,
    parse_keyring_json,
    sign_request,
    validate_nonce,
    validate_timestamp_window,
    verify_request_signature,
)


SECRET = bytes(range(32))
FIELDS = {
    "method": "POST",
    "canonical_path": "/api/v1/runtime/mhr-rigs/rig-1/frames",
    "body_sha256": "0" * 64,
    "timestamp": "1735689600",
    "nonce": "MDEyMzQ1Njc4OWFiY2RlZg",
    "runtime_id": "runtime-a",
    "key_id": "key-1",
}


def test_canonical_message_has_stable_cross_runtime_vector():
    expected = (
        "MDL-MHR-RUNTIME-REQUEST-V1\nPOST\n"
        "/api/v1/runtime/mhr-rigs/rig-1/frames\n"
        + "0" * 64
        + "\n1735689600\nMDEyMzQ1Njc4OWFiY2RlZg\nruntime-a\nkey-1"
    ).encode()
    assert build_canonical_message(**FIELDS) == expected
    assert sign_request(SECRET, **FIELDS) == "q9jUvFG4OBYaNK7GMjGLHHYATCr2lbc_kUXbl8crWyY"


def test_valid_signature_passes_within_timestamp_window():
    signature = sign_request(SECRET, **FIELDS)
    assert verify_request_signature(
        secret=SECRET, signature=signature, now=1735689600, **FIELDS
    )


@pytest.mark.parametrize("offset", [-60, 60])
def test_timestamp_window_inclusive_boundaries_pass(offset):
    assert validate_timestamp_window(
        str(1735689600 + offset), now=1735689600, max_skew_seconds=60
    ) == 1735689600 + offset


@pytest.mark.parametrize("offset", [-61, 61])
def test_timestamp_outside_window_is_rejected(offset):
    with pytest.raises(MhrRuntimeRequestAuthError):
        validate_timestamp_window(
            str(1735689600 + offset), now=1735689600, max_skew_seconds=60
        )


@pytest.mark.parametrize("timestamp", ["", "-1", "+1", "01", "1.0", "1e3", " 1"])
def test_timestamp_must_be_canonical_decimal(timestamp):
    with pytest.raises(MhrRuntimeRequestAuthError):
        validate_timestamp_window(timestamp, now=1)


@pytest.mark.parametrize("nonce", ["", "short", "MDEyMzQ1Njc4OWFiY2RlZg=", "bad+chars/"])
def test_nonce_must_be_unpadded_base64url_with_at_least_128_bits(nonce):
    with pytest.raises(MhrRuntimeRequestAuthError):
        validate_nonce(nonce)


def test_valid_nonce_decodes_to_sixteen_bytes():
    assert validate_nonce(FIELDS["nonce"]) == b"0123456789abcdef"


@pytest.mark.parametrize(
    "field,value",
    [
        ("method", "post"),
        ("method", "GET\nPOST"),
        ("canonical_path", "/path?query=1"),
        ("canonical_path", "//host/path"),
        ("canonical_path", "/path\nforged"),
        ("body_sha256", "A" * 64),
        ("runtime_id", "runtime id"),
        ("key_id", "key/id"),
    ],
)
def test_canonical_message_rejects_ambiguous_fields(field, value):
    altered = dict(FIELDS)
    altered[field] = value
    with pytest.raises(MhrRuntimeRequestAuthError):
        build_canonical_message(**altered)


@pytest.mark.parametrize("field", ["body_sha256", "method", "canonical_path", "runtime_id", "key_id"])
def test_signature_does_not_survive_signed_field_tampering(field):
    signature = sign_request(SECRET, **FIELDS)
    altered = dict(FIELDS)
    if field == "body_sha256":
        altered[field] = "1" * 64
    elif field == "method":
        altered[field] = "PUT"
    elif field == "canonical_path":
        altered[field] = altered[field] + "/tampered"
    elif field == "runtime_id":
        altered[field] = "runtime-b"
    else:
        altered[field] = "key-2"
    assert not verify_request_signature(
        secret=SECRET, signature=signature, now=1735689600, **altered
    )


def test_wrong_secret_and_malformed_signature_are_rejected():
    signature = sign_request(SECRET, **FIELDS)
    assert not verify_request_signature(
        secret=b"x" * 32, signature=signature, now=1735689600, **FIELDS
    )
    with pytest.raises(MhrRuntimeRequestAuthError):
        verify_request_signature(
            secret=SECRET, signature="not-a-signature", now=1735689600, **FIELDS
        )


def test_short_hmac_secret_is_rejected():
    with pytest.raises(MhrRuntimeRequestAuthError):
        sign_request(b"too-short", **FIELDS)


def test_keyring_parses_valid_separate_runtime_keys():
    encoded = base64.b64encode(SECRET).decode()
    keyring = parse_keyring_json(json.dumps([
        {"runtime_id": "runtime-a", "key_id": "key-1", "secret_base64": encoded}
    ]))
    assert keyring[("runtime-a", "key-1")].secret == SECRET


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "not-json",
        "{}",
        "[]",
        '[{"runtime_id":"runtime-a","key_id":"key-1","secret_base64":"!!!!"}]',
        '[{"runtime_id":"runtime-a","key_id":"key-1","secret_base64":"c2hvcnQ="}]',
        '[{"runtime_id":"runtime-a","key_id":"key-1","secret_base64":"'
        + base64.b64encode(SECRET).decode()
        + '","unexpected":true}]',
    ],
)
def test_invalid_keyring_fails_closed(raw):
    with pytest.raises(MhrRuntimeAuthConfigError):
        parse_keyring_json(raw)


def test_keyring_rejects_duplicate_runtime_key_pair():
    entry = {"runtime_id": "runtime-a", "key_id": "key-1", "secret_base64": base64.b64encode(SECRET).decode()}
    with pytest.raises(MhrRuntimeAuthConfigError):
        parse_keyring_json(json.dumps([entry, entry]))
