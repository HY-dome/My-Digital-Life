"""持久化沙盒世界与经过来源校验的事件接收。"""

import hashlib
import json
import math
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import (
    SimulationEventRecord,
    SimulationSessionRecord,
    WorldObjectRecord,
    WorldObservationRecord,
    WorldObjectTrackRecord,
    SimulationTickRecord,
)
from .experience_feedback import EVENT_RULES, apply_simulated_experience


class SimulationWorldError(ValueError):
    """当沙盒世界操作违反状态约束或来源校验规则时抛出。"""


def _json_object(value: dict, *, limit: int, label: str) -> dict:
    if not isinstance(value, dict):
        raise SimulationWorldError(f"{label} must be a JSON object")
    try:
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise SimulationWorldError(f"{label} must contain finite JSON data") from exc
    if len(encoded) > limit:
        raise SimulationWorldError(f"{label} exceeds {limit} characters")
    return json.loads(encoded)


def create_simulation(
    db: Session, *, entity_id: str, scene_name: str, seed: int = 0,
    world_state: dict | None = None,
) -> dict:
    if not isinstance(scene_name, str) or not scene_name.strip() or len(scene_name) > 120:
        raise SimulationWorldError("scene_name must contain 1 to 120 characters")
    if isinstance(seed, bool) or not isinstance(seed, int) or not -(2**31) <= seed < 2**31:
        raise SimulationWorldError("seed must be a signed 32-bit integer")
    state = _json_object(world_state or {}, limit=8000, label="world_state")
    now = datetime.now(timezone.utc)
    record = SimulationSessionRecord(
        simulation_id=str(uuid4()), entity_id=entity_id, scene_name=scene_name.strip(),
        status="running", seed=seed, world_state=state, created_at=now, updated_at=now,
    )
    db.add(record)
    db.commit()
    return {
        "simulation_id": record.simulation_id, "entity_id": entity_id,
        "scene_name": record.scene_name, "status": record.status, "seed": seed,
        "world_state": state, "created_at": record.created_at,
    }


def add_world_object(
    db: Session, *, entity_id: str, simulation_id: str, kind: str,
    name: str, properties: dict | None = None, position: dict | None = None,
) -> dict:
    if kind not in {"agent", "prop", "hazard", "location", "resource"}:
        raise SimulationWorldError("Unsupported world object kind")
    if not isinstance(name, str) or not name.strip() or len(name) > 120:
        raise SimulationWorldError("Object name must contain 1 to 120 characters")
    session = db.scalar(select(SimulationSessionRecord).where(
        SimulationSessionRecord.simulation_id == simulation_id,
        SimulationSessionRecord.entity_id == entity_id,
    ))
    if session is None or session.status != "running":
        raise SimulationWorldError("A running simulation owned by this life is required")
    props = _json_object(properties or {}, limit=4000, label="properties")
    coords = _json_object(position or {}, limit=1000, label="position")
    for axis in ("x", "y", "z"):
        if axis in coords and (
            isinstance(coords[axis], bool) or not isinstance(coords[axis], (int, float))
            or not -100000 <= coords[axis] <= 100000
        ):
            raise SimulationWorldError("Position coordinates must be finite numbers within bounds")
    record = WorldObjectRecord(
        object_id=str(uuid4()), simulation_id=simulation_id, entity_id=entity_id,
        kind=kind, name=name.strip(), properties=props, position=coords, is_active=True,
    )
    db.add(record)
    db.commit()
    return {
        "object_id": record.object_id, "simulation_id": simulation_id,
        "entity_id": entity_id, "kind": kind, "name": record.name,
        "properties": props, "position": coords, "is_active": True,
        "revision": record.revision, "is_visible": record.is_visible,
        "last_observed_at": record.last_observed_at,
        "last_observation_confidence": record.last_observation_confidence,
    }


def _observation_request_sha256(
    *, observation_type: str, subject_object_id: str | None,
    payload: dict, observed_at: datetime | None,
) -> str:
    identity = {
        "observation_type": observation_type,
        "subject_object_id": subject_object_id,
        "payload": payload,
        "observed_at": observed_at.astimezone(timezone.utc).isoformat() if observed_at is not None else None,
    }
    encoded = json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _observation_response(record: WorldObservationRecord, *, duplicate: bool) -> dict:
    return {
        "observation_id": record.observation_id,
        "simulation_id": record.simulation_id,
        "entity_id": record.entity_id,
        "observation_type": record.observation_type,
        "subject_object_id": record.subject_object_id,
        "external_observation_id": record.external_observation_id,
        "payload": record.payload,
        "observed_at": record.observed_at,
        "world_update": record.world_update_result or {
            "requested": "world_update" in (record.payload or {}),
            "applied": False,
            "reason": "result_unavailable_for_legacy_observation",
            "object_revision": None,
        },
        "duplicate": duplicate,
    }


def record_observation(
    db: Session, *, entity_id: str, simulation_id: str, observation_type: str,
    payload: dict, subject_object_id: str | None = None,
    observed_at: datetime | None = None,
    external_observation_id: str | None = None,
) -> dict:
    allowed = {"visual", "proximity", "collision", "state_change", "interaction", "system"}
    if observation_type not in allowed:
        raise SimulationWorldError("Unsupported observation type")
    data = _json_object(payload, limit=4000, label="observation payload")
    if external_observation_id is not None:
        if (
            not isinstance(external_observation_id, str)
            or not external_observation_id.strip()
            or len(external_observation_id) > 128
        ):
            raise SimulationWorldError("external_observation_id must contain 1 to 128 non-whitespace characters")
        external_observation_id = external_observation_id.strip()
    timestamp = observed_at or datetime.now(timezone.utc)
    request_sha256 = (
        _observation_request_sha256(
            observation_type=observation_type,
            subject_object_id=subject_object_id,
            payload=data,
            observed_at=observed_at,
        )
        if external_observation_id is not None else None
    )
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise SimulationWorldError("observed_at must be timezone-aware")
    session = db.scalar(select(SimulationSessionRecord).where(
        SimulationSessionRecord.simulation_id == simulation_id,
        SimulationSessionRecord.entity_id == entity_id,
    ))
    if session is None:
        raise SimulationWorldError("A running simulation owned by this life is required")
    if external_observation_id is not None:
        existing = db.scalar(select(WorldObservationRecord).where(
            WorldObservationRecord.simulation_id == simulation_id,
            WorldObservationRecord.external_observation_id == external_observation_id,
        ))
        if existing is not None:
            if existing.request_sha256 != request_sha256:
                raise SimulationWorldError(
                    "external_observation_id was already used with different observation content"
                )
            return _observation_response(existing, duplicate=True)
    if session.status != "running":
        raise SimulationWorldError(f"Invalid simulation transition: {session.status} -> observation")
    if subject_object_id is not None:
        obj = db.scalar(select(WorldObjectRecord).where(
            WorldObjectRecord.object_id == subject_object_id,
            WorldObjectRecord.simulation_id == simulation_id,
            WorldObjectRecord.entity_id == entity_id,
            WorldObjectRecord.is_active.is_(True),
        ))
        if obj is None:
            raise SimulationWorldError("Observation subject must be an active object in this simulation")
    record = WorldObservationRecord(
        observation_id=str(uuid4()), simulation_id=simulation_id, entity_id=entity_id,
        subject_object_id=subject_object_id, observation_type=observation_type,
        external_observation_id=external_observation_id,
        request_sha256=request_sha256,
        payload=data, observed_at=timestamp, created_at=datetime.now(timezone.utc),
    )
    world_update_result = {
        "requested": "world_update" in data,
        "applied": False,
        "reason": "no_explicit_world_update",
        "object_revision": None,
    }
    world_update = data.get("world_update")
    if "world_update" in data and world_update is None:
        raise SimulationWorldError("world_update must be an object")
    if world_update is not None:
        if not isinstance(world_update, dict):
            raise SimulationWorldError("world_update must be an object")
        allowed_update_keys = {"expected_revision", "confidence", "position", "is_visible"}
        if set(world_update) - allowed_update_keys:
            raise SimulationWorldError("world_update contains unsupported fields")
        if subject_object_id is None:
            raise SimulationWorldError("world_update requires an explicitly identified subject_object_id")
        expected_revision = world_update.get("expected_revision")
        confidence = world_update.get("confidence")
        if isinstance(expected_revision, bool) or not isinstance(expected_revision, int) or expected_revision < 1:
            raise SimulationWorldError("world_update.expected_revision must be a positive integer")
        if (
            isinstance(confidence, bool) or not isinstance(confidence, (int, float))
            or not math.isfinite(float(confidence)) or not 0 <= float(confidence) <= 1
        ):
            raise SimulationWorldError("world_update.confidence must be a finite number between 0 and 1")
        if "is_visible" in world_update and not isinstance(world_update["is_visible"], bool):
            raise SimulationWorldError("world_update.is_visible must be a boolean")
        position_update = world_update.get("position")
        if position_update is not None:
            position_update = _json_object(position_update, limit=1000, label="world_update.position")
            if not position_update or set(position_update) - {"x", "y", "z"}:
                raise SimulationWorldError("world_update.position must contain one or more x/y/z coordinates")
            for axis, coordinate in position_update.items():
                if (
                    isinstance(coordinate, bool) or not isinstance(coordinate, (int, float))
                    or not math.isfinite(float(coordinate)) or abs(float(coordinate)) > 100000
                ):
                    raise SimulationWorldError("world_update.position coordinates must be finite and within bounds")
        if position_update is None and "is_visible" not in world_update:
            raise SimulationWorldError("world_update must change position or visibility")
        observed_utc = timestamp.astimezone(timezone.utc)
        now_utc = datetime.now(timezone.utc)
        age_seconds = (now_utc - observed_utc).total_seconds()
        if age_seconds < -60 or age_seconds > 300:
            world_update_result["reason"] = "observation_timestamp_outside_update_window"
        elif float(confidence) < 0.8:
            world_update_result["reason"] = "confidence_below_update_threshold"
        else:
            target = db.scalar(select(WorldObjectRecord).where(
                WorldObjectRecord.object_id == subject_object_id,
                WorldObjectRecord.simulation_id == simulation_id,
                WorldObjectRecord.entity_id == entity_id,
                WorldObjectRecord.is_active.is_(True),
            ).with_for_update())
            if target is None:
                raise SimulationWorldError("Observation subject must be an active object in this simulation")
            if target.revision != expected_revision:
                world_update_result["reason"] = "stale_object_revision"
                world_update_result["object_revision"] = target.revision
            else:
                if position_update is not None:
                    next_position = dict(target.position or {})
                    next_position.update({axis: float(value) for axis, value in position_update.items()})
                    target.position = next_position
                if "is_visible" in world_update:
                    target.is_visible = world_update["is_visible"]
                target.last_observed_at = observed_utc
                target.last_observation_confidence = float(confidence)
                target.revision += 1
                world_update_result.update({
                    "applied": True,
                    "reason": "applied",
                    "object_revision": target.revision,
                })
    record.world_update_result = world_update_result
    db.add(record)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if external_observation_id is None:
            raise
        existing = db.scalar(select(WorldObservationRecord).where(
            WorldObservationRecord.simulation_id == simulation_id,
            WorldObservationRecord.external_observation_id == external_observation_id,
        ))
        if existing is None:
            raise
        if existing.request_sha256 != request_sha256:
            raise SimulationWorldError(
                "external_observation_id was already used with different observation content"
            )
        return _observation_response(existing, duplicate=True)
    return _observation_response(record, duplicate=False)


def record_simulation_event(
    db: Session, *, entity_id: str, simulation_id: str, external_event_id: str,
    event_type: str, observation_ids: list[str], payload: dict | None = None,
) -> dict:
    """先持久化事件并核验观测来源，再且仅应用一次反馈。"""
    if not isinstance(external_event_id, str) or not external_event_id.strip() or len(external_event_id) > 128:
        raise SimulationWorldError("external_event_id must contain 1 to 128 characters")
    if event_type not in EVENT_RULES:
        raise SimulationWorldError("Unsupported simulation event type")
    if event_type == "goal_step_completed":
        raise SimulationWorldError(
            "Goal progress requires an independently verified plan-execution result; "
            "generic simulation observations are insufficient"
        )
    if not isinstance(observation_ids, list) or not 1 <= len(observation_ids) <= 10:
        raise SimulationWorldError("One to ten observation IDs are required")
    if any(not isinstance(value, str) or not value for value in observation_ids) or len(set(observation_ids)) != len(observation_ids):
        raise SimulationWorldError("Observation IDs must be unique non-empty strings")
    data = _json_object(payload or {}, limit=4000, label="event payload")
    session = db.scalar(select(SimulationSessionRecord).where(
        SimulationSessionRecord.simulation_id == simulation_id,
        SimulationSessionRecord.entity_id == entity_id,
    ))
    if session is None or session.status != "running":
        raise SimulationWorldError("A running simulation owned by this life is required")
    observations = db.scalars(select(WorldObservationRecord).where(
        WorldObservationRecord.simulation_id == simulation_id,
        WorldObservationRecord.entity_id == entity_id,
        WorldObservationRecord.observation_id.in_(observation_ids),
    )).all()
    if len(observations) != len(observation_ids):
        raise SimulationWorldError("Every observation ID must resolve to a persisted observation in this simulation")
    existing = db.scalar(select(SimulationEventRecord).where(
        SimulationEventRecord.simulation_id == simulation_id,
        SimulationEventRecord.external_event_id == external_event_id,
    ))
    if existing is not None:
        if existing.event_type != event_type or existing.observation_ids != observation_ids or existing.payload != data:
            raise SimulationWorldError("external_event_id was already used for a different event")
        if existing.status == "processed":
            return {
                "event_id": existing.event_id, "status": existing.status,
                "feedback_id": existing.feedback_id, "duplicate": True,
            }
        event = existing
    else:
        event = SimulationEventRecord(
            event_id=str(uuid4()), simulation_id=simulation_id, entity_id=entity_id,
            external_event_id=external_event_id, event_type=event_type,
            observation_ids=observation_ids, payload=data, status="recorded",
            created_at=datetime.now(timezone.utc),
        )
        db.add(event)
        db.commit()

    evidence = {"simulation_id": simulation_id, "observation_ids": observation_ids}
    goal_id = data.get("goal_id")
    progress_delta = data.get("progress_delta")
    try:
        feedback = apply_simulated_experience(
            db, entity_id=entity_id, external_event_id=f"{simulation_id}:{external_event_id}",
            event_type=event_type, evidence=evidence,
            goal_id=goal_id, progress_delta=progress_delta,
        )
    except Exception:
        db.rollback()
        raise
    event.status = "processed"
    event.feedback_id = feedback["feedback_id"]
    event.processed_at = datetime.now(timezone.utc)
    db.commit()
    return {
        "event_id": event.event_id, "status": event.status,
        "feedback_id": event.feedback_id, "duplicate": feedback["duplicate"],
    }


def set_simulation_status(
    db: Session, *, entity_id: str, simulation_id: str, status: str,
) -> dict:
    transitions = {
        "running": {"paused", "completed", "aborted"},
        "paused": {"running", "aborted"},
        "created": {"running", "aborted"},
    }
    if status not in {"running", "paused", "completed", "aborted"}:
        raise SimulationWorldError("Unsupported simulation status")
    record = db.scalar(select(SimulationSessionRecord).where(
        SimulationSessionRecord.simulation_id == simulation_id,
        SimulationSessionRecord.entity_id == entity_id,
    ).with_for_update())
    if record is None:
        raise SimulationWorldError("Simulation not found for this life")
    if status not in transitions.get(record.status, set()):
        raise SimulationWorldError(f"Invalid simulation transition: {record.status} -> {status}")
    record.status = status
    record.updated_at = datetime.now(timezone.utc)
    db.commit()
    return {"simulation_id": simulation_id, "status": status}


def step_simulation(
    db: Session, *, entity_id: str, simulation_id: str, delta_seconds: float,
) -> dict:
    """将沙盒世界按一个有界、确定性的运动学时间步长向前推进。"""
    if isinstance(delta_seconds, bool) or not isinstance(delta_seconds, (int, float)):
        raise SimulationWorldError("delta_seconds must be a number")
    if not math.isfinite(float(delta_seconds)) or not 0 < float(delta_seconds) <= 1:
        raise SimulationWorldError("delta_seconds must be greater than 0 and at most 1 second")
    session = db.scalar(select(SimulationSessionRecord).where(
        SimulationSessionRecord.simulation_id == simulation_id,
        SimulationSessionRecord.entity_id == entity_id,
    ).with_for_update())
    if session is None or session.status != "running":
        raise SimulationWorldError("A running simulation owned by this life is required")
    objects = db.scalars(select(WorldObjectRecord).where(
        WorldObjectRecord.simulation_id == simulation_id,
        WorldObjectRecord.entity_id == entity_id,
        WorldObjectRecord.is_active.is_(True),
    ).order_by(WorldObjectRecord.object_id).limit(101)).all()
    if len(objects) > 100:
        raise SimulationWorldError("A simulation step is limited to 100 active objects")
    current_tick = db.scalar(select(func.max(SimulationTickRecord.tick_index)).where(
        SimulationTickRecord.simulation_id == simulation_id,
    )) or 0
    tick_index = int(current_tick) + 1
    dt = float(delta_seconds)
    updates = []
    for obj in objects:
        props = obj.properties if isinstance(obj.properties, dict) else {}
        velocity = props.get("velocity", {})
        if not velocity:
            continue
        if not isinstance(velocity, dict):
            raise SimulationWorldError("Object velocity must be a coordinate object")
        before = {axis: float(obj.position.get(axis, 0.0)) for axis in ("x", "y", "z")}
        after = {}
        for axis in ("x", "y", "z"):
            speed = velocity.get(axis, 0.0)
            if isinstance(speed, bool) or not isinstance(speed, (int, float)) or not math.isfinite(float(speed)) or abs(float(speed)) > 1000:
                raise SimulationWorldError("Velocity components must be finite and within 1000 units/second")
            coordinate = before[axis] + float(speed) * dt
            if not math.isfinite(coordinate) or abs(coordinate) > 100000:
                raise SimulationWorldError("Simulation position exceeded the world coordinate bound")
            after[axis] = round(coordinate, 6)
        obj.position = after
        obj.revision += 1
        updates.append({
            "object_id": obj.object_id, "before": before, "after": after,
            "revision": obj.revision,
        })
    collisions = []
    timestamp = datetime.now(timezone.utc)
    for index, first in enumerate(objects):
        p1 = {axis: float(first.position.get(axis, 0.0)) for axis in ("x", "y", "z")}
        r1 = first.properties.get("collision_radius", 0.5) if isinstance(first.properties, dict) else 0.5
        if isinstance(r1, bool) or not isinstance(r1, (int, float)) or not math.isfinite(float(r1)) or not 0 <= float(r1) <= 10:
            raise SimulationWorldError("Collision radius must be between 0 and 10")
        for second in objects[index + 1:]:
            p2 = {axis: float(second.position.get(axis, 0.0)) for axis in ("x", "y", "z")}
            r2 = second.properties.get("collision_radius", 0.5) if isinstance(second.properties, dict) else 0.5
            if isinstance(r2, bool) or not isinstance(r2, (int, float)) or not math.isfinite(float(r2)) or not 0 <= float(r2) <= 10:
                raise SimulationWorldError("Collision radius must be between 0 and 10")
            distance = math.sqrt(sum((p1[axis] - p2[axis]) ** 2 for axis in ("x", "y", "z")))
            if distance <= float(r1) + float(r2):
                collision = {
                    "object_a": first.object_id, "object_b": second.object_id,
                    "distance": round(distance, 6),
                    "penetration": round(float(r1) + float(r2) - distance, 6),
                }
                collisions.append(collision)
                db.add(WorldObservationRecord(
                    observation_id=str(uuid4()), simulation_id=simulation_id,
                    entity_id=entity_id, subject_object_id=first.object_id,
                    observation_type="collision",
                    payload=collision,
                    observed_at=timestamp, created_at=timestamp,
                ))
    tick = SimulationTickRecord(
        tick_id=str(uuid4()), simulation_id=simulation_id, entity_id=entity_id,
        tick_index=tick_index, delta_seconds=dt,
        object_updates=updates, collisions=collisions, created_at=timestamp,
    )
    state = dict(session.world_state or {})
    state["tick_index"] = tick_index
    state["simulation_time_seconds"] = round(float(state.get("simulation_time_seconds", 0.0)) + dt, 6)
    session.world_state = state
    session.updated_at = timestamp
    db.add(tick)
    db.commit()
    return {
        "simulation_id": simulation_id, "tick_index": tick_index,
        "simulation_time_seconds": state["simulation_time_seconds"],
        "delta_seconds": dt, "object_updates": updates, "collisions": collisions,
    }


_TRACK_LOST_AFTER_MISSES = 3
_TRACK_UPDATE_MIN_CONFIDENCE = 0.6
_TRACK_VISIBLE_MIN_CONFIDENCE = 0.8

# A live tracker is expected to refresh at video-frame cadence. Five seconds
# tolerates short network jitter while preventing a disconnected camera from
# keeping an object visible indefinitely.
_TRACK_EVIDENCE_TTL_SECONDS = 5.0


def _track_evidence_age_seconds(track: WorldObjectTrackRecord, now: datetime) -> float | None:
    observed = track.last_observed_at
    if not isinstance(observed, datetime):
        return None
    if observed.tzinfo is None or observed.utcoffset() is None:
        observed = observed.replace(tzinfo=timezone.utc)
    try:
        return (now - observed.astimezone(timezone.utc)).total_seconds()
    except (OverflowError, ValueError):
        return None


def reconcile_world_object_track_visibility(
    db: Session, *, entity_id: str, simulation_id: str, object_id: str,
    now: datetime | None = None,
) -> dict:
    """Expire stale camera evidence and reconcile the aggregate object visibility."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise SimulationWorldError("Reconciliation time must be timezone-aware")
    current = current.astimezone(timezone.utc)
    target = db.scalar(select(WorldObjectRecord).where(
        WorldObjectRecord.object_id == object_id,
        WorldObjectRecord.simulation_id == simulation_id,
        WorldObjectRecord.entity_id == entity_id,
        WorldObjectRecord.is_active.is_(True),
    ).with_for_update())
    if target is None:
        raise SimulationWorldError("Track object must be active in this simulation")
    tracks = db.scalars(select(WorldObjectTrackRecord).where(
        WorldObjectTrackRecord.simulation_id == simulation_id,
        WorldObjectTrackRecord.entity_id == entity_id,
        WorldObjectTrackRecord.object_id == object_id,
    ).with_for_update()).all()
    fresh_tracks = []
    expired_tracks = []
    for item in tracks:
        age = _track_evidence_age_seconds(item, current)
        fresh = (
            item.status != "lost"
            and age is not None
            and -60.0 <= age <= _TRACK_EVIDENCE_TTL_SECONDS
        )
        if fresh:
            fresh_tracks.append(item)
        elif item.status != "lost":
            expired_tracks.append(item)
    previous_visibility = target.is_visible
    # Do not overwrite an object's initial visibility until it has at least one
    # tracker record. Once tracked, visibility is derived from fresh evidence.
    if tracks:
        target.is_visible = bool(fresh_tracks)
        if target.is_visible != previous_visibility:
            target.revision += 1
    return {
        "is_visible": target.is_visible,
        "visibility_changed": target.is_visible != previous_visibility,
        "active_track_count": len(fresh_tracks),
        "expired_track_count": len(expired_tracks),
        "visibility_evidence": (
            "one_or_more_fresh_tracks" if fresh_tracks
            else "all_tracks_lost_or_expired" if tracks
            else "no_track_evidence"
        ),
        "object_revision": target.revision,
    }


def world_track_evidence_snapshot(track: WorldObjectTrackRecord, *, now: datetime | None = None) -> dict:
    """Return a read-only freshness projection without rewriting track history."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        current = current.replace(tzinfo=timezone.utc)
    age = _track_evidence_age_seconds(track, current.astimezone(timezone.utc))
    fresh = (
        track.status != "lost"
        and age is not None
        and -60.0 <= age <= _TRACK_EVIDENCE_TTL_SECONDS
    )
    return {
        "evidence_status": "lost" if track.status == "lost" else "fresh" if fresh else "expired",
        "evidence_fresh": fresh,
        "evidence_age_seconds": round(age, 6) if age is not None else None,
        "evidence_ttl_seconds": _TRACK_EVIDENCE_TTL_SECONDS,
    }


def update_world_track(
    db: Session, *, entity_id: str, simulation_id: str, object_id: str,
    source_id: str, track_id: str, frame_sequence: int, detection_state: str,
    confidence: float, observed_at: datetime | None = None,
) -> dict:
    """Persist explicit tracker evidence; never infer identity or 3D position here."""
    if not isinstance(source_id, str) or not source_id.strip() or len(source_id) > 128:
        raise SimulationWorldError("source_id must contain 1 to 128 characters")
    if not isinstance(track_id, str) or not track_id.strip() or len(track_id) > 128:
        raise SimulationWorldError("track_id must contain 1 to 128 characters")
    if isinstance(frame_sequence, bool) or not isinstance(frame_sequence, int) or frame_sequence < 1:
        raise SimulationWorldError("frame_sequence must be a positive integer")
    if detection_state not in {"visible", "occluded", "missing"}:
        raise SimulationWorldError("Unsupported track detection_state")
    if (
        isinstance(confidence, bool) or not isinstance(confidence, (int, float))
        or not math.isfinite(float(confidence)) or not 0 <= float(confidence) <= 1
    ):
        raise SimulationWorldError("Track confidence must be finite and between 0 and 1")
    if float(confidence) < _TRACK_UPDATE_MIN_CONFIDENCE:
        raise SimulationWorldError("Track confidence is below the update threshold")
    if detection_state == "visible" and float(confidence) < _TRACK_VISIBLE_MIN_CONFIDENCE:
        raise SimulationWorldError("Visible track confidence must be at least 0.8")
    timestamp = observed_at or datetime.now(timezone.utc)
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise SimulationWorldError("Track observed_at must be timezone-aware")
    observed_utc = timestamp.astimezone(timezone.utc)
    now_utc = datetime.now(timezone.utc)
    age_seconds = (now_utc - observed_utc).total_seconds()
    if age_seconds < -60 or age_seconds > 300:
        raise SimulationWorldError("Track observation timestamp is outside the accepted window")

    session = db.scalar(select(SimulationSessionRecord).where(
        SimulationSessionRecord.simulation_id == simulation_id,
        SimulationSessionRecord.entity_id == entity_id,
    ).with_for_update())
    if session is None or session.status != "running":
        raise SimulationWorldError("A running simulation owned by this life is required")
    target = db.scalar(select(WorldObjectRecord).where(
        WorldObjectRecord.object_id == object_id,
        WorldObjectRecord.simulation_id == simulation_id,
        WorldObjectRecord.entity_id == entity_id,
        WorldObjectRecord.is_active.is_(True),
    ).with_for_update())
    if target is None:
        raise SimulationWorldError("Track object must be active in this simulation")

    normalized_source = source_id.strip()
    normalized_track = track_id.strip()
    event_payload = {
        "object_id": object_id,
        "source_id": normalized_source,
        "track_id": normalized_track,
        "frame_sequence": frame_sequence,
        "detection_state": detection_state,
        "confidence": float(confidence),
        # Omitted timestamps are server-generated and must not break retry idempotency.
        "observed_at": observed_utc.isoformat() if observed_at is not None else None,
    }
    event_sha = hashlib.sha256(json.dumps(
        event_payload, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")).hexdigest()
    track = db.scalar(select(WorldObjectTrackRecord).where(
        WorldObjectTrackRecord.simulation_id == simulation_id,
        WorldObjectTrackRecord.source_id == normalized_source,
        WorldObjectTrackRecord.track_id == normalized_track,
    ).with_for_update())
    if track is not None:
        if track.object_id != object_id:
            raise SimulationWorldError("Track identity is already bound to a different world object")
        if frame_sequence == track.last_frame_sequence:
            if track.last_event_sha256 != event_sha:
                raise SimulationWorldError("Frame sequence was reused with different track evidence")
            return {
                "track_record_id": track.track_record_id,
                "object_id": track.object_id,
                "source_id": track.source_id,
                "track_id": track.track_id,
                "status": track.status,
                "consecutive_misses": track.consecutive_misses,
                "last_frame_sequence": track.last_frame_sequence,
                "confidence": track.confidence,
                "last_seen_at": track.last_seen_at,
                "last_observed_at": track.last_observed_at,
                "duplicate": True,
                "world_visibility_changed": False,
                "world_object_revision": target.revision,
            }
        if frame_sequence < track.last_frame_sequence:
            raise SimulationWorldError("Out-of-order track frame sequence")
    elif detection_state == "missing":
        raise SimulationWorldError("A track must first be established by a visible or occluded detection")

    if track is None:
        track = WorldObjectTrackRecord(
            track_record_id=str(uuid4()),
            simulation_id=simulation_id,
            entity_id=entity_id,
            object_id=object_id,
            source_id=normalized_source,
            track_id=normalized_track,
            status="visible" if detection_state == "visible" else "occluded",
            last_frame_sequence=frame_sequence,
            last_event_sha256=event_sha,
            consecutive_misses=0,
            confidence=float(confidence),
            last_seen_at=observed_utc if detection_state == "visible" else None,
            last_observed_at=observed_utc,
        )
        db.add(track)
    else:
        if detection_state == "visible":
            track.status = "visible"
            track.consecutive_misses = 0
            track.last_seen_at = observed_utc
        elif detection_state == "occluded":
            track.status = "occluded"
            track.consecutive_misses = 0
        else:
            track.consecutive_misses += 1
            track.status = "lost" if track.consecutive_misses >= _TRACK_LOST_AFTER_MISSES else "occluded"
        track.last_frame_sequence = frame_sequence
        track.last_event_sha256 = event_sha
        track.confidence = float(confidence)
        track.last_observed_at = observed_utc

    # Aggregate fresh evidence across cameras; disconnected sources expire after
    # the bounded evidence TTL even when no further frame arrives.
    db.flush()
    visibility = reconcile_world_object_track_visibility(
        db, entity_id=entity_id, simulation_id=simulation_id,
        object_id=object_id, now=now_utc,
    )
    active_tracks = visibility["active_track_count"]
    visibility_changed = visibility["visibility_changed"]
    db.commit()
    db.refresh(track)
    return {
        "track_record_id": track.track_record_id,
        "object_id": track.object_id,
        "source_id": track.source_id,
        "track_id": track.track_id,
        "status": track.status,
        "consecutive_misses": track.consecutive_misses,
        "last_frame_sequence": track.last_frame_sequence,
        "confidence": track.confidence,
        "last_seen_at": track.last_seen_at,
        "last_observed_at": track.last_observed_at,
        "duplicate": False,
        "world_visibility_changed": visibility_changed,
        "active_track_count": active_tracks,
        "expired_track_count": visibility["expired_track_count"],
        "visibility_evidence": visibility["visibility_evidence"],
        "world_object_revision": target.revision,
    }
