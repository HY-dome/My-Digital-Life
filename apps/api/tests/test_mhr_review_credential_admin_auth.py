import hashlib
import json

import pytest

from app.ai.mhr_review_credential_admin_auth import (
    MhrReviewCredentialAdminAuthError,
    authenticate_review_credential_admin_authorization,
    parse_review_credential_admin_keyring_json,
)


def test_review_credential_admin_auth_accepts_dedicated_token():
    token = "review-credential-admin-token-" + "x" * 40
    ring = parse_review_credential_admin_keyring_json(json.dumps([{
        "operator_id": "credential-operator-1",
        "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
    }]))
    assert authenticate_review_credential_admin_authorization(
        f"Bearer {token}", ring
    ) == "credential-operator-1"


def test_review_credential_admin_auth_rejects_wrong_token_and_scheme():
    token = "review-credential-admin-token-" + "x" * 40
    ring = parse_review_credential_admin_keyring_json(json.dumps([{
        "operator_id": "credential-operator-1",
        "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
    }]))
    with pytest.raises(MhrReviewCredentialAdminAuthError):
        authenticate_review_credential_admin_authorization("Basic " + token, ring)
    with pytest.raises(MhrReviewCredentialAdminAuthError):
        authenticate_review_credential_admin_authorization("Bearer " + "y" * 50, ring)


def test_review_credential_admin_keyring_rejects_duplicate_and_invalid_entries():
    with pytest.raises(MhrReviewCredentialAdminAuthError):
        parse_review_credential_admin_keyring_json(json.dumps([
            {"operator_id": "same", "token_sha256": "a" * 64},
            {"operator_id": "same", "token_sha256": "b" * 64},
        ]))
    with pytest.raises(MhrReviewCredentialAdminAuthError):
        parse_review_credential_admin_keyring_json("{}")
