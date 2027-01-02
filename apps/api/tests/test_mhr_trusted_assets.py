from datetime import datetime, timezone
import hashlib

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.ai.mhr_trusted_assets import (
    MhrTrustedAssetError,
    MhrTrustedAssetStore,
    read_active_trusted_asset,
    register_trusted_asset,
)
from app.database import Base
from app.models import LifeRecord, MhrTrustedAssetRecord, UserRecord


@pytest.fixture
def asset_context(tmp_path):
    engine = create_engine("sqlite://")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    store = MhrTrustedAssetStore(tmp_path / "trusted-assets")
    with factory() as db:
        db.add(UserRecord(user_id="owner-1", username="owner-1", password_hash="x", is_active=True))
        db.add(UserRecord(user_id="other-1", username="other-1", password_hash="x", is_active=True))
        db.flush()
        db.add(LifeRecord(entity_id="life-1", owner_user_id="owner-1"))
        db.commit()
        yield db, store
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def test_content_addressed_asset_registration_and_server_recomputed_digest(asset_context):
    db, store = asset_context
    payload = b"trusted-source-model-bytes"
    asset = register_trusted_asset(
        db, store, entity_id="life-1", uploader_user_id="owner-1",
        asset_kind="source_model", content=payload, media_type="model/gltf-binary",
        now=datetime(2026, 12, 30, tzinfo=timezone.utc),
    )
    db.commit()
    assert asset.sha256 == hashlib.sha256(payload).hexdigest()
    assert asset.storage_key == f"{asset.sha256[:2]}/{asset.sha256[2:]}"
    row, actual = read_active_trusted_asset(
        db, store, asset_id=asset.asset_id, entity_id="life-1", asset_kind="source_model"
    )
    assert row.asset_id == asset.asset_id
    assert actual == payload


def test_asset_versions_supersede_previous_but_keep_old_bytes_immutable(asset_context):
    db, store = asset_context
    first = register_trusted_asset(
        db, store, entity_id="life-1", uploader_user_id="owner-1",
        asset_kind="target_rig", content=b"rig-v1",
    )
    db.commit()
    second = register_trusted_asset(
        db, store, entity_id="life-1", uploader_user_id="owner-1",
        asset_kind="target_rig", content=b"rig-v2",
    )
    db.commit()
    assert (first.revision, first.status) == (1, "superseded")
    assert (second.revision, second.status) == (2, "active")
    with pytest.raises(MhrTrustedAssetError, match="已替换"):
        read_active_trusted_asset(
            db, store, asset_id=first.asset_id, entity_id="life-1", asset_kind="target_rig"
        )
    assert store.read_verified(first.storage_key, first.sha256, first.byte_size) == b"rig-v1"


def test_asset_storage_detects_tampering_and_rejects_symlink(tmp_path):
    store = MhrTrustedAssetStore(tmp_path / "store")
    digest, key, size = store.put(b"original")
    target = store.root / key
    target.write_bytes(b"tampered")
    with pytest.raises(MhrTrustedAssetError, match="摘要或长度"):
        store.read_verified(key, digest, size)

    other = tmp_path / "outside"
    other.write_bytes(b"outside")
    target.unlink()
    target.symlink_to(other)
    with pytest.raises(MhrTrustedAssetError, match="普通文件"):
        store.read_verified(key, digest, size)


def test_asset_registration_rejects_foreign_owner_duplicate_and_unsupported_kind(asset_context):
    db, store = asset_context
    with pytest.raises(MhrTrustedAssetError, match="不属于"):
        register_trusted_asset(
            db, store, entity_id="life-1", uploader_user_id="other-1",
            asset_kind="source_model", content=b"foreign",
        )
    with pytest.raises(MhrTrustedAssetError, match="不支持"):
        register_trusted_asset(
            db, store, entity_id="life-1", uploader_user_id="owner-1",
            asset_kind="executable", content=b"bad",
        )
    register_trusted_asset(
        db, store, entity_id="life-1", uploader_user_id="owner-1",
        asset_kind="metadata", content=b"metadata-v1",
    )
    db.commit()
    with pytest.raises(MhrTrustedAssetError, match="已登记"):
        register_trusted_asset(
            db, store, entity_id="life-1", uploader_user_id="owner-1",
            asset_kind="metadata", content=b"metadata-v1",
        )


@pytest.mark.parametrize("payload", [b"", "not-bytes", b"x" * (100 * 1024 * 1024 + 1)])
def test_store_rejects_empty_wrong_type_and_oversized_payload(tmp_path, payload):
    store = MhrTrustedAssetStore(tmp_path / "store")
    with pytest.raises(MhrTrustedAssetError):
        store.put(payload)



def test_identical_content_can_be_referenced_by_multiple_lives(tmp_path):
    engine = create_engine("sqlite://")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    store = MhrTrustedAssetStore(tmp_path / "shared-content")
    with factory() as db:
        db.add_all([
            UserRecord(user_id="owner-a", username="owner-a", password_hash="x", is_active=True),
            UserRecord(user_id="owner-b", username="owner-b", password_hash="x", is_active=True),
        ])
        db.flush()
        db.add_all([
            LifeRecord(entity_id="life-a", owner_user_id="owner-a"),
            LifeRecord(entity_id="life-b", owner_user_id="owner-b"),
        ])
        db.commit()
        first = register_trusted_asset(
            db, store, entity_id="life-a", uploader_user_id="owner-a",
            asset_kind="source_model", content=b"shared model bytes",
        )
        db.commit()
        second = register_trusted_asset(
            db, store, entity_id="life-b", uploader_user_id="owner-b",
            asset_kind="source_model", content=b"shared model bytes",
        )
        db.commit()
        assert first.sha256 == second.sha256
        assert first.storage_key == second.storage_key
        assert first.asset_id != second.asset_id
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def test_store_rejects_symlinked_digest_bucket(tmp_path):
    store = MhrTrustedAssetStore(tmp_path / "store")
    outside = tmp_path / "outside"
    outside.mkdir()
    digest = hashlib.sha256(b"bucket-attack").hexdigest()
    (store.root / digest[:2]).symlink_to(outside, target_is_directory=True)
    with pytest.raises(MhrTrustedAssetError, match="符号链接"):
        store.put(b"bucket-attack")
