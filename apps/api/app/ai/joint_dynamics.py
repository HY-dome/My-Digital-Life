"""Sandbox rotational joint dynamics driven by recorded muscle torque proposals.

Uses a bounded diagonal-inertia, viscous-damping approximation. It is not a
full rigid-body solver and never connects to physical actuators.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import (
    BodyPoseRecord, BodyRigRecord, JointDynamicsFrameRecord, JointDynamicsProfileRecord,
    MuscleActivationFrameRecord, MuscleProfileRecord, SimulationSessionRecord,
)
from .body_kinematics import _euler_xyz_to_quaternion, _quaternion_to_euler_xyz, apply_body_pose
from .muscle_dynamics import step_muscle_activation


class JointDynamicsError(ValueError):
    """Raised when joint dynamics configuration or stepping is invalid."""


def _finite_float(value, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise JointDynamicsError(f"{label} must contain finite numbers")
    try:
        number = float(value)
    except (OverflowError, TypeError, ValueError):
        raise JointDynamicsError(f"{label} must contain finite numbers") from None
    if not math.isfinite(number):
        raise JointDynamicsError(f"{label} must contain finite numbers")
    return number


def _triple(value, label: str, low: float, high: float, *, strict_low: bool = False) -> list[float]:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise JointDynamicsError(f"{label} must contain exactly three numbers")
    result = []
    for component in value:
        number = _finite_float(component, label)
        if (number <= low if strict_low else number < low) or number > high:
            raise JointDynamicsError(f"{label} values are outside supported bounds")
        result.append(number)
    return result


def configure_joint_dynamics(
    db: Session, *, entity_id: str, simulation_id: str, rig_id: str,
    joint_name: str, inertia_kg_m2: list[float],
    damping_nm_s_rad: list[float], max_torque_nm: list[float],
    max_speed_rad_s: list[float],
) -> dict:
    session = db.scalar(select(SimulationSessionRecord).where(
        SimulationSessionRecord.simulation_id == simulation_id,
        SimulationSessionRecord.entity_id == entity_id,
    ).with_for_update())
    if session is None or session.status != "running":
        raise JointDynamicsError("A running simulation owned by this life is required")
    rig = db.scalar(select(BodyRigRecord).where(
        BodyRigRecord.rig_id == rig_id,
        BodyRigRecord.simulation_id == simulation_id,
        BodyRigRecord.entity_id == entity_id,
    ))
    if rig is None:
        raise JointDynamicsError("Body rig not found for this life and simulation")
    if joint_name not in {joint["name"] for joint in rig.hierarchy}:
        raise JointDynamicsError("Joint name is not present in this rig")
    inertia = _triple(inertia_kg_m2, "inertia_kg_m2", 0.0001, 100, strict_low=True)
    damping = _triple(damping_nm_s_rad, "damping_nm_s_rad", 0, 1000)
    max_torque = _triple(max_torque_nm, "max_torque_nm", 0.001, 10000, strict_low=True)
    max_speed = _triple(max_speed_rad_s, "max_speed_rad_s", 0.001, 50, strict_low=True)
    existing = db.scalar(select(JointDynamicsProfileRecord).where(
        JointDynamicsProfileRecord.rig_id == rig_id,
        JointDynamicsProfileRecord.joint_name == joint_name,
    ))
    if existing:
        raise JointDynamicsError("Joint dynamics profile already exists")
    record = JointDynamicsProfileRecord(
        profile_id=str(uuid4()), rig_id=rig_id, entity_id=entity_id,
        joint_name=joint_name, inertia_kg_m2=inertia,
        damping_nm_s_rad=damping, max_torque_nm=max_torque,
        max_speed_rad_s=max_speed, created_at=datetime.now(timezone.utc),
    )
    db.add(record)
    db.commit()
    return {"profile_id": record.profile_id, "rig_id": rig_id, "joint_name": joint_name}


def step_joint_dynamics(
    db: Session, *, entity_id: str, simulation_id: str, rig_id: str,
    delta_seconds: float, commit: bool = True,
) -> dict:
    dt = _finite_float(delta_seconds, "delta_seconds")
    if not 0.001 <= dt <= 0.05:
        raise JointDynamicsError("delta_seconds must be between 0.001 and 0.05 seconds")
    session = db.scalar(select(SimulationSessionRecord).where(
        SimulationSessionRecord.simulation_id == simulation_id,
        SimulationSessionRecord.entity_id == entity_id,
    ).with_for_update())
    if session is None or session.status != "running":
        raise JointDynamicsError("A running simulation owned by this life is required")
    rig = db.scalar(select(BodyRigRecord).where(
        BodyRigRecord.rig_id == rig_id,
        BodyRigRecord.simulation_id == simulation_id,
        BodyRigRecord.entity_id == entity_id,
    ))
    if rig is None:
        raise JointDynamicsError("Body rig not found for this life and simulation")
    profiles = db.scalars(select(JointDynamicsProfileRecord).where(
        JointDynamicsProfileRecord.entity_id == entity_id,
        JointDynamicsProfileRecord.rig_id == rig_id,
    ).order_by(JointDynamicsProfileRecord.joint_name).limit(128)).all()
    if not profiles:
        raise JointDynamicsError("No joint dynamics profiles are configured for this rig")
    latest_pose = db.scalar(select(BodyPoseRecord).where(
        BodyPoseRecord.entity_id == entity_id,
        BodyPoseRecord.simulation_id == simulation_id,
        BodyPoseRecord.rig_id == rig_id,
    ).order_by(BodyPoseRecord.revision.desc()).limit(1))
    if latest_pose is None:
        raise JointDynamicsError("A persisted body pose is required before joint dynamics")
    muscle_profiles = db.scalars(select(MuscleProfileRecord).where(
        MuscleProfileRecord.entity_id == entity_id,
        MuscleProfileRecord.rig_id == rig_id,
    ).limit(256)).all()
    torque_by_joint: dict[str, list[float]] = {}
    for muscle in muscle_profiles:
        frame = db.scalar(select(MuscleActivationFrameRecord).where(
            MuscleActivationFrameRecord.entity_id == entity_id,
            MuscleActivationFrameRecord.simulation_id == simulation_id,
            MuscleActivationFrameRecord.rig_id == rig_id,
            MuscleActivationFrameRecord.muscle_id == muscle.muscle_id,
        ).order_by(MuscleActivationFrameRecord.revision.desc()).limit(1))
        if frame is None:
            continue
        contributions = frame.joint_torque_vectors_nm or {
            muscle.target_joint: [component * frame.torque_nm for component in muscle.torque_axis_xyz]
        }
        for target_joint, vector in contributions.items():
            if target_joint not in {profile.joint_name for profile in profiles}:
                continue
            torque = torque_by_joint.setdefault(target_joint, [0.0, 0.0, 0.0])
            for axis in range(3):
                torque[axis] += vector[axis]

    current_rotations = dict(latest_pose.requested_rotations or {})
    result_frames = []
    now = datetime.now(timezone.utc)
    for profile in profiles:
        previous = db.scalar(select(JointDynamicsFrameRecord).where(
            JointDynamicsFrameRecord.profile_id == profile.profile_id,
            JointDynamicsFrameRecord.entity_id == entity_id,
            JointDynamicsFrameRecord.simulation_id == simulation_id,
            JointDynamicsFrameRecord.rig_id == rig_id,
        ).order_by(JointDynamicsFrameRecord.revision.desc()).limit(1))
        if previous:
            old_angle = previous.angle_xyz_rad
            old_velocity = previous.angular_velocity_xyz_rad_s
        else:
            initial_rotation = current_rotations.get(profile.joint_name, [0.0, 0.0, 0.0, 1.0])
            old_angle = _quaternion_to_euler_xyz(initial_rotation)
            old_velocity = [0.0, 0.0, 0.0]
        requested_torque = torque_by_joint.get(profile.joint_name, [0.0, 0.0, 0.0])
        applied_torque = [
            max(-profile.max_torque_nm[i], min(profile.max_torque_nm[i], requested_torque[i]))
            for i in range(3)
        ]
        velocity = []
        angle = []
        bounds = rig.joint_limits.get(profile.joint_name, {"min": [-math.pi] * 3, "max": [math.pi] * 3})
        for axis in range(3):
            acceleration = (
                applied_torque[axis] - profile.damping_nm_s_rad[axis] * old_velocity[axis]
            ) / profile.inertia_kg_m2[axis]
            speed = max(-profile.max_speed_rad_s[axis], min(
                profile.max_speed_rad_s[axis], old_velocity[axis] + acceleration * dt,
            ))
            position = old_angle[axis] + speed * dt
            position = max(bounds["min"][axis], min(bounds["max"][axis], position))
            if position in (bounds["min"][axis], bounds["max"][axis]) and (
                (position == bounds["min"][axis] and speed < 0)
                or (position == bounds["max"][axis] and speed > 0)
            ):
                speed = 0.0
            velocity.append(speed)
            angle.append(position)
        current_rotations[profile.joint_name] = _euler_xyz_to_quaternion(angle)
        revision = int(db.scalar(select(func.max(JointDynamicsFrameRecord.revision)).where(
            JointDynamicsFrameRecord.profile_id == profile.profile_id,
        )) or 0) + 1
        frame = JointDynamicsFrameRecord(
            frame_id=str(uuid4()), profile_id=profile.profile_id, rig_id=rig_id,
            simulation_id=simulation_id, entity_id=entity_id, revision=revision,
            applied_torque_nm=applied_torque, angle_xyz_rad=angle,
            angular_velocity_xyz_rad_s=velocity, created_at=now,
        )
        db.add(frame)
        result_frames.append({
            "joint_name": profile.joint_name, "revision": revision,
            "applied_torque_nm": applied_torque,
            "angle_xyz_rad": angle, "angular_velocity_xyz_rad_s": velocity,
        })
    pose = apply_body_pose(
        db, entity_id=entity_id, simulation_id=simulation_id,
        rig_id=rig_id, rotations=current_rotations, commit=False,
    )
    if commit:
        db.commit()
    return {
        "rig_id": rig_id, "delta_seconds": dt,
        "joint_states": result_frames, "body_pose_revision": pose["revision"],
        "dynamics_status": "sandbox_simulation_only",
    }



def step_body_control(
    db: Session, *, entity_id: str, simulation_id: str, rig_id: str,
    excitations: dict[str, float], delta_seconds: float,
    expected_pose_revision: int | None = None, commit: bool = True,
) -> dict:
    """Advance one bounded sandbox step, optionally inside a caller-owned transaction."""
    dt = _finite_float(delta_seconds, "delta_seconds")
    if not 0.001 <= dt <= 0.05:
        raise JointDynamicsError("delta_seconds must be between 0.001 and 0.05 seconds")
    session = db.scalar(select(SimulationSessionRecord).where(
        SimulationSessionRecord.simulation_id == simulation_id,
        SimulationSessionRecord.entity_id == entity_id,
    ).with_for_update())
    if session is None or session.status != "running":
        raise JointDynamicsError("A running simulation owned by this life is required")
    latest_pose = db.scalar(select(BodyPoseRecord).where(
        BodyPoseRecord.entity_id == entity_id,
        BodyPoseRecord.simulation_id == simulation_id,
        BodyPoseRecord.rig_id == rig_id,
    ).order_by(BodyPoseRecord.revision.desc()).limit(1))
    if latest_pose is None:
        raise JointDynamicsError("A persisted body pose is required before body control")
    if expected_pose_revision is not None:
        if isinstance(expected_pose_revision, bool) or not isinstance(expected_pose_revision, int) or expected_pose_revision < 0:
            raise JointDynamicsError("expected_pose_revision must be a non-negative integer")
        if latest_pose.revision != expected_pose_revision:
            raise JointDynamicsError(
                f"Body control revision conflict: expected {expected_pose_revision}, current {latest_pose.revision}"
            )
    # Validate the downstream joint step before the muscle step commits its
    # activation frames. Without this preflight, a missing pose/profile could
    # leave muscle state advanced while the corresponding joint step failed.
    has_joint_profile = db.scalar(select(JointDynamicsProfileRecord.profile_id).where(
        JointDynamicsProfileRecord.entity_id == entity_id,
        JointDynamicsProfileRecord.rig_id == rig_id,
    ).limit(1))
    if has_joint_profile is None:
        raise JointDynamicsError("No joint dynamics profiles are configured for this rig")
    configured_joint_names = set(db.scalars(select(JointDynamicsProfileRecord.joint_name).where(
        JointDynamicsProfileRecord.entity_id == entity_id,
        JointDynamicsProfileRecord.rig_id == rig_id,
    )).all())
    configured_muscles = db.scalars(select(MuscleProfileRecord).where(
        MuscleProfileRecord.entity_id == entity_id,
        MuscleProfileRecord.rig_id == rig_id,
    )).all()
    for muscle in configured_muscles:
        target_names = [muscle.target_joint] + [
            item["target_joint"] for item in (muscle.joint_contributions or [])
        ]
        missing_targets = set(target_names) - configured_joint_names
        if missing_targets:
            raise JointDynamicsError(
                "Joint dynamics profiles are missing for muscle targets: "
                + ", ".join(sorted(missing_targets))
            )
    try:
        muscle_state = step_muscle_activation(
            db, entity_id=entity_id, simulation_id=simulation_id,
            rig_id=rig_id, excitations=excitations,
            delta_seconds=dt, commit=False,
        )
        # SessionLocal disables autoflush. Publish the current muscle frame
        # inside this transaction before joint dynamics reads its torque map.
        db.flush()
        joint_state = step_joint_dynamics(
            db, entity_id=entity_id, simulation_id=simulation_id,
            rig_id=rig_id, delta_seconds=float(delta_seconds), commit=False,
        )
        # Make the new pose and joint frame visible to the next substep.
        db.flush()
        if commit:
            db.commit()
    except Exception:
        db.rollback()
        raise
    return {
        "rig_id": rig_id, "muscle_state": muscle_state,
        "joint_state": joint_state,
        "control_status": "sandbox_only",
    }
