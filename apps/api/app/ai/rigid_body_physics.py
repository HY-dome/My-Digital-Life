"""Bounded sandbox rigid-body translation with a static ground contact plane.

This is a single-body translational approximation, not a general collision solver.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import (
    BodyPoseRecord, BodyRigRecord, RigidBodyFrameRecord,
    RigidBodyProfileRecord, SimulationSessionRecord,
)
from .body_kinematics import _finite_vector, apply_body_pose


class RigidBodyPhysicsError(ValueError):
    """Raised when a rigid-body profile or simulation step is invalid."""


def _finite_scalar(value, label: str, low: float, high: float, *, inclusive_low: bool = True) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise RigidBodyPhysicsError(f"{label} must be a finite number")
    number = float(value)
    if (number < low if inclusive_low else number <= low) or number > high:
        raise RigidBodyPhysicsError(f"{label} is outside supported bounds")
    return number


def configure_rigid_body(
    db: Session, *, entity_id: str, simulation_id: str, rig_id: str,
    mass_kg: float, collision_radius_m: float,
    restitution: float = 0.0, friction: float = 0.6,
) -> dict:
    session = db.scalar(select(SimulationSessionRecord).where(
        SimulationSessionRecord.simulation_id == simulation_id,
        SimulationSessionRecord.entity_id == entity_id,
    ).with_for_update())
    if session is None or session.status != "running":
        raise RigidBodyPhysicsError("A running simulation owned by this life is required")
    rig = db.scalar(select(BodyRigRecord).where(
        BodyRigRecord.rig_id == rig_id,
        BodyRigRecord.simulation_id == simulation_id,
        BodyRigRecord.entity_id == entity_id,
    ))
    if rig is None:
        raise RigidBodyPhysicsError("Body rig not found for this life and simulation")
    existing = db.scalar(select(RigidBodyProfileRecord).where(
        RigidBodyProfileRecord.rig_id == rig_id,
    ))
    if existing is not None:
        raise RigidBodyPhysicsError("Rigid-body profile already exists for this rig")
    mass = _finite_scalar(mass_kg, "mass_kg", 0.01, 10000, inclusive_low=True)
    radius = _finite_scalar(collision_radius_m, "collision_radius_m", 0.01, 10, inclusive_low=True)
    bounce = _finite_scalar(restitution, "restitution", 0, 1)
    surface_friction = _finite_scalar(friction, "friction", 0, 2)
    profile = RigidBodyProfileRecord(
        profile_id=str(uuid4()), rig_id=rig_id, simulation_id=simulation_id,
        entity_id=entity_id, mass_kg=mass, collision_radius_m=radius,
        restitution=bounce, friction=surface_friction,
        created_at=datetime.now(timezone.utc),
    )
    db.add(profile)
    db.commit()
    return {
        "profile_id": profile.profile_id, "rig_id": rig_id,
        "mass_kg": mass, "collision_radius_m": radius,
        "restitution": bounce, "friction": surface_friction,
    }


def step_rigid_body(
    db: Session, *, entity_id: str, simulation_id: str, rig_id: str,
    delta_seconds: float,
) -> dict:
    dt = _finite_scalar(delta_seconds, "delta_seconds", 0.001, 0.05)
    session = db.scalar(select(SimulationSessionRecord).where(
        SimulationSessionRecord.simulation_id == simulation_id,
        SimulationSessionRecord.entity_id == entity_id,
    ).with_for_update())
    if session is None or session.status != "running":
        raise RigidBodyPhysicsError("A running simulation owned by this life is required")
    profile = db.scalar(select(RigidBodyProfileRecord).where(
        RigidBodyProfileRecord.entity_id == entity_id,
        RigidBodyProfileRecord.simulation_id == simulation_id,
        RigidBodyProfileRecord.rig_id == rig_id,
    ))
    if profile is None:
        raise RigidBodyPhysicsError("Rigid-body profile is not configured for this rig")
    rig = db.scalar(select(BodyRigRecord).where(
        BodyRigRecord.rig_id == rig_id,
        BodyRigRecord.simulation_id == simulation_id,
        BodyRigRecord.entity_id == entity_id,
    ))
    latest_pose = db.scalar(select(BodyPoseRecord).where(
        BodyPoseRecord.entity_id == entity_id,
        BodyPoseRecord.simulation_id == simulation_id,
        BodyPoseRecord.rig_id == rig_id,
    ).order_by(BodyPoseRecord.revision.desc()).limit(1))
    if rig is None or latest_pose is None:
        raise RigidBodyPhysicsError("A registered rig and persisted body pose are required")

    world = session.world_state or {}
    gravity = _finite_vector(world.get("gravity_xyz_m_s2", [0.0, -9.81, 0.0]), 3, "gravity_xyz_m_s2")
    if any(abs(value) > 100 for value in gravity):
        raise RigidBodyPhysicsError("gravity_xyz_m_s2 exceeds supported bounds")
    ground_y = _finite_scalar(world.get("ground_plane_y_m", 0.0), "ground_plane_y_m", -10000, 10000)
    previous = db.scalar(select(RigidBodyFrameRecord).where(
        RigidBodyFrameRecord.profile_id == profile.profile_id,
    ).order_by(RigidBodyFrameRecord.revision.desc()).limit(1))
    if previous is None:
        position = list(latest_pose.root_position_m or [0.0, 0.0, 0.0])
        velocity = [0.0, 0.0, 0.0]
    else:
        position = list(previous.position_xyz_m)
        velocity = list(previous.velocity_xyz_m_s)

    acceleration = list(gravity)
    pre_contact_velocity = [
        velocity[axis] + acceleration[axis] * dt for axis in range(3)
    ]
    next_position = [
        position[axis] + pre_contact_velocity[axis] * dt for axis in range(3)
    ]
    next_velocity = list(pre_contact_velocity)
    contact = False
    normal_impulse = 0.0
    friction_impulse = 0.0
    floor_height = ground_y + profile.collision_radius_m
    if next_position[1] < floor_height:
        contact = True
        next_position[1] = floor_height
        incoming_vertical = min(0.0, pre_contact_velocity[1])
        next_velocity[1] = -profile.restitution * incoming_vertical
        normal_impulse = profile.mass_kg * (next_velocity[1] - incoming_vertical)
        tangential_speed = math.hypot(next_velocity[0], next_velocity[2])
        max_friction_impulse = profile.friction * normal_impulse
        if tangential_speed > 1e-12 and max_friction_impulse > 0:
            requested_friction_impulse = profile.mass_kg * tangential_speed
            friction_impulse = min(max_friction_impulse, requested_friction_impulse)
            reduction = friction_impulse / (profile.mass_kg * tangential_speed)
            next_velocity[0] *= 1.0 - reduction
            next_velocity[2] *= 1.0 - reduction
        acceleration[1] = (next_velocity[1] - velocity[1]) / dt
        acceleration[0] = (next_velocity[0] - velocity[0]) / dt
        acceleration[2] = (next_velocity[2] - velocity[2]) / dt

    pose = apply_body_pose(
        db, entity_id=entity_id, simulation_id=simulation_id,
        rig_id=rig_id, rotations=dict(latest_pose.requested_rotations or {}),
        root_position_m=next_position,
    )
    revision = int(db.scalar(select(func.max(RigidBodyFrameRecord.revision)).where(
        RigidBodyFrameRecord.profile_id == profile.profile_id,
    )) or 0) + 1
    frame = RigidBodyFrameRecord(
        frame_id=str(uuid4()), profile_id=profile.profile_id, rig_id=rig_id,
        simulation_id=simulation_id, entity_id=entity_id, revision=revision,
        position_xyz_m=next_position, velocity_xyz_m_s=next_velocity,
        acceleration_xyz_m_s2=acceleration, contact_ground=contact,
        normal_impulse_ns=normal_impulse, friction_impulse_ns=friction_impulse,
        created_at=datetime.now(timezone.utc),
    )
    db.add(frame)
    db.commit()
    return {
        "rig_id": rig_id, "revision": revision, "delta_seconds": dt,
        "position_xyz_m": next_position, "velocity_xyz_m_s": next_velocity,
        "acceleration_xyz_m_s2": acceleration, "contact_ground": contact,
        "normal_impulse_ns": normal_impulse,
        "friction_impulse_ns": friction_impulse,
        "body_pose_revision": pose["revision"],
        "physics_status": "sandbox_translation_only",
    }
