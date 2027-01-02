import hashlib
import json

import pytest

from app.ai.mhr_runtime_admin_auth import (
    MhrRuntimeAdminAuthError,
    authenticate_runtime_admin_authorization,
    authenticate_runtime_admin_token,
    parse_runtime_admin_keyring_json,
)


TOKEN_A = "runtime-admin-token-a-" + "a" * 40
TOKEN_B = "runtime-admin-token-b-" + "b" * 40


def _keyring():
    return parse_runtime_admin_keyring_json(json.dumps([
        {
            "operator_id": "operator-alice",
            "token_sha256": hashlib.sha256(TOKEN_A.encode()).hexdigest(),
        },
        {
            "operator_id": "operator-bob",
            "token_sha256": hashlib.sha256(TOKEN_B.encode()).hexdigest(),
        },
    ]))


def test_runtime_admin_tokens_resolve_distinct_operator_identities():
    keyring = _keyring()
    assert authenticate_runtime_admin_token(TOKEN_A, keyring) == "operator-alice"
    assert authenticate_runtime_admin_token(TOKEN_B, keyring) == "operator-bob"


def test_runtime_admin_authorization_requires_bearer_scheme():
    keyring = _keyring()
    assert authenticate_runtime_admin_authorization(
        f"Bearer {TOKEN_A}", keyring
    ) == "operator-alice"
    for header in ("", "Basic abc", f"Bearer {TOKEN_A} extra", TOKEN_A):
        with pytest.raises(MhrRuntimeAdminAuthError):
            authenticate_runtime_admin_authorization(header, keyring)


def test_unknown_or_short_runtime_admin_token_is_rejected():
    keyring = _keyring()
    for token in ("x" * 31, "z" * 64):
        with pytest.raises(MhrRuntimeAdminAuthError):
            authenticate_runtime_admin_token(token, keyring)


@pytest.mark.parametrize("raw", [
    "",
    "{}",
    "[]",
    json.dumps([{"operator_id": "bad id", "token_sha256": "a" * 64}]),
    json.dumps([{"operator_id": "alice", "token_sha256": "A" * 64}]),
    json.dumps([
        {"operator_id": "alice", "token_sha256": "a" * 64},
        {"operator_id": "alice", "token_sha256": "b" * 64},
    ]),
    json.dumps([
        {"operator_id": "alice", "token_sha256": "a" * 64},
        {"operator_id": "bob", "token_sha256": "a" * 64},
    ]),
    json.dumps([{"operator_id": "alice", "token_sha256": "a" * 64, "token": "secret"}]),
])
def test_invalid_runtime_admin_keyrings_fail_closed(raw):
    with pytest.raises(MhrRuntimeAdminAuthError):
        parse_runtime_admin_keyring_json(raw)


def test_runtime_admin_keyring_does_not_retain_plaintext_tokens():
    keyring = _keyring()
    rendered = repr(keyring)
    assert TOKEN_A not in rendered
    assert TOKEN_B not in rendered


def test_shared_api_auth_token_is_not_a_runtime_admin_credential():
    shared_api_token = "shared-api-auth-token-" + "c" * 40
    dedicated_keyring = parse_runtime_admin_keyring_json(json.dumps([
        {
            "operator_id": "operator-dedicated",
            "token_sha256": hashlib.sha256(TOKEN_A.encode()).hexdigest(),
        },
    ]))
    assert shared_api_token != TOKEN_A
    with pytest.raises(MhrRuntimeAdminAuthError):
        authenticate_runtime_admin_token(shared_api_token, dedicated_keyring)
