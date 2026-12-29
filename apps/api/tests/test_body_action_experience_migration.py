from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect


def test_all_migrations_create_independent_body_action_experience_candidates(tmp_path, monkeypatch):
    api_root = Path(__file__).resolve().parents[1]
    database_path = tmp_path / "migration-test.sqlite"
    database_url = f"sqlite:///{database_path}"
    monkeypatch.setenv("DATABASE_URL", database_url)

    config = Config(str(api_root / "alembic.ini"))
    config.set_main_option("script_location", str(api_root / "migrations"))
    command.upgrade(config, "heads")

    engine = create_engine(database_url)
    try:
        inspector = inspect(engine)
        assert "body_action_experience_candidates" in inspector.get_table_names()
        columns = {column["name"] for column in inspector.get_columns("body_action_experience_candidates")}
        assert {
            "candidate_id",
            "entity_id",
            "plan_id",
            "simulation_id",
            "parent_plan_hash",
            "failure_checkpoint_hash",
            "candidate_sha256",
            "failed_step",
            "candidate",
            "status",
            "created_by",
            "reviewed_by",
            "review_note",
            "reviewed_at",
            "promoted_memory_id",
            "created_at",
        }.issubset(columns)
        foreign_keys = inspector.get_foreign_keys("body_action_experience_candidates")
        assert any(
            key["name"] == "fk_body_action_experience_candidate_promoted_memory"
            and key["referred_table"] == "memory_records"
            and key["constrained_columns"] == ["promoted_memory_id"]
            and key["referred_columns"] == ["memory_id"]
            for key in foreign_keys
        )
        world_columns = {
            column["name"] for column in inspector.get_columns("world_objects")
        }
        assert {
            "revision",
            "is_visible",
            "last_observed_at",
            "last_observation_confidence",
        }.issubset(world_columns)
        world_checks = inspector.get_check_constraints("world_objects")
        world_check_names = {item["name"] for item in world_checks}
        assert "ck_world_object_revision_positive" in world_check_names
        assert "ck_world_object_observation_confidence" in world_check_names
        observation_columns = {
            column["name"] for column in inspector.get_columns("world_observations")
        }
        assert {
            "external_observation_id", "request_sha256", "world_update_result",
        }.issubset(observation_columns)
        assert "world_object_tracks" in inspector.get_table_names()
        assert "camera_calibrations" in inspector.get_table_names()
        assert "camera_source_heartbeats" in inspector.get_table_names()
        heartbeat_columns = {column["name"] for column in inspector.get_columns("camera_source_heartbeats")}
        assert {"heartbeat_id", "simulation_id", "entity_id", "source_id", "last_heartbeat_at", "created_at", "updated_at"}.issubset(heartbeat_columns)
        heartbeat_columns = {column["name"] for column in inspector.get_columns("camera_source_heartbeats")}
        assert {"pending_sync_id", "pending_server_received_at", "pending_server_sent_at", "last_sync_id", "clock_offset_ms", "clock_round_trip_ms", "clock_synced_at"}.issubset(heartbeat_columns)
        heartbeat_uniques = inspector.get_unique_constraints("camera_source_heartbeats")
        assert any(
            item["name"] == "uq_camera_source_heartbeat"
            and item["column_names"] == ["simulation_id", "source_id"]
            for item in heartbeat_uniques
        )
        camera_columns={column["name"] for column in inspector.get_columns("camera_calibrations")}
        assert {"camera_id","simulation_id","entity_id","source_id","revision","image_width","image_height","intrinsics","camera_to_world","distortion_model","distortion_coefficients","calibration_status","created_at","updated_at"}.issubset(camera_columns)
        camera_uniques=inspector.get_unique_constraints("camera_calibrations")
        assert any(item["name"]=="uq_camera_calibration_source" and item["column_names"]==["simulation_id","source_id"] for item in camera_uniques)
        assert "camera_calibrations" in inspector.get_table_names()
        camera_columns = {column["name"] for column in inspector.get_columns("camera_calibrations")}
        assert {
            "camera_id", "simulation_id", "entity_id", "source_id", "revision",
            "image_width", "image_height", "intrinsics", "camera_to_world",
            "distortion_model", "distortion_coefficients", "calibration_status",
            "created_at", "updated_at",
        }.issubset(camera_columns)
        camera_uniques = inspector.get_unique_constraints("camera_calibrations")
        assert any(
            item["name"] == "uq_camera_calibration_source"
            and item["column_names"] == ["simulation_id", "source_id"]
            for item in camera_uniques
        )
        track_columns = {
            column["name"] for column in inspector.get_columns("world_object_tracks")
        }
        assert {
            "track_record_id", "simulation_id", "entity_id", "object_id",
            "source_id", "track_id", "status", "last_frame_sequence",
            "last_event_sha256", "consecutive_misses", "confidence",
            "last_seen_at", "last_observed_at", "created_at", "updated_at",
        }.issubset(track_columns)
        track_uniques = inspector.get_unique_constraints("world_object_tracks")
        assert any(
            item["name"] == "uq_world_track_source_identity"
            and item["column_names"] == ["simulation_id", "source_id", "track_id"]
            for item in track_uniques
        )
        observation_uniques = inspector.get_unique_constraints("world_observations")
        assert any(
            item["name"] == "uq_world_observation_external_id"
            and item["column_names"] == ["simulation_id", "external_observation_id"]
            for item in observation_uniques
        )
    finally:
        engine.dispose()
