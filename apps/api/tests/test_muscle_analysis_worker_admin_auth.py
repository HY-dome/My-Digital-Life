import hashlib
import json

import pytest

from app.ai.muscle_analysis_worker_admin_auth import (
    AnalysisWorkerAdminAuthError,
    authenticate_analysis_worker_admin_authorization,
    parse_analysis_worker_admin_keyring_json,
)


TOKEN = "worker-admin-token-with-at-least-32-characters"


def test_worker_admin_keyring_authenticates_operator_without_storing_token():
    raw = json.dumps([{
        "operator_id": "worker-security-admin",
        "token_sha256": hashlib.sha256(TOKEN.encode()).hexdigest(),
    }])
    keyring = parse_analysis_worker_admin_keyring_json(raw)
    assert authenticate_analysis_worker_admin_authorization(
        f"Bearer {TOKEN}", keyring,
    ) == "worker-security-admin"


@pytest.mark.parametrize("raw", [
    "",
    "{}",
    "[]",
    '[{"operator_id":"admin","token_sha256":"not-a-hash"}]',
    '[{"operator_id":"admin","token_sha256":"' + "a" * 64 + '","unexpected":true}]',
])
def test_worker_admin_keyring_rejects_invalid_configuration(raw):
    with pytest.raises(AnalysisWorkerAdminAuthError):
        parse_analysis_worker_admin_keyring_json(raw)


def test_worker_admin_auth_rejects_invalid_or_unknown_token():
    keyring = parse_analysis_worker_admin_keyring_json(json.dumps([{
        "operator_id": "worker-security-admin",
        "token_sha256": hashlib.sha256(TOKEN.encode()).hexdigest(),
    }]))
    with pytest.raises(AnalysisWorkerAdminAuthError):
        authenticate_analysis_worker_admin_authorization("Bearer wrong-token", keyring)
    with pytest.raises(AnalysisWorkerAdminAuthError):
        authenticate_analysis_worker_admin_authorization(TOKEN, keyring)



def test_worker_admin_keyring_rejects_duplicate_json_fields():
    raw = (
        '[{"operator_id":"first","operator_id":"second",'
        '"token_sha256":"' + "a" * 64 + '"}]'
    )
    with pytest.raises(AnalysisWorkerAdminAuthError, match="重复字段"):
        parse_analysis_worker_admin_keyring_json(raw)


def test_worker_admin_auth_rejects_invalid_unicode_token():
    keyring = parse_analysis_worker_admin_keyring_json(json.dumps([{
        "operator_id": "worker-security-admin",
        "token_sha256": hashlib.sha256(TOKEN.encode()).hexdigest(),
    }]))
    with pytest.raises(AnalysisWorkerAdminAuthError):
        authenticate_analysis_worker_admin_authorization("Bearer " + "\ud800" * 32, keyring)
