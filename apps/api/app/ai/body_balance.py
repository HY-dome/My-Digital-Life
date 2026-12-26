"""Explicit-mass center-of-mass and support-polygon balance estimation."""
from __future__ import annotations

import math
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import (
    BalanceControlProposalRecord, BodyBalanceFrameRecord, BodyBalanceProfileRecord, BodyPoseRecord,
    BodyRigRecord, SimulationSessionRecord,
)
from .body_kinematics import _euler_xyz_to_quaternion, _finite_vector, _normalize_quaternion, _qmul, _qrotate, apply_body_pose


class BodyBalanceError(ValueError):
    """Raised when balance profiles or evaluations are invalid."""


def _convex_hull(points: list[tuple[float, float]]) -> list[list[float]]:
    unique = sorted(set((float(x), float(z)) for x, z in points))
    if len(unique) <= 1:
        return [[x, z] for x, z in unique]

    def cross(origin, a, b):
        return (a[0] - origin[0]) * (b[1] - origin[1]) - (a[1] - origin[1]) * (b[0] - origin[0])

    lower = []
    for point in unique:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], point) <= 0:
            lower.pop()
        lower.append(point)
    upper = []
    for point in reversed(unique):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], point) <= 0:
            upper.pop()
        upper.append(point)
    return [[x, z] for x, z in lower[:-1] + upper[:-1]]


def _distance_to_segment(point, start, end) -> float:
    dx, dz = end[0] - start[0], end[1] - start[1]
    length_sq = dx * dx + dz * dz
    if length_sq <= 1e-16:
        return math.hypot(point[0] - start[0], point[1] - start[1])
    t = max(0.0, min(1.0, ((point[0] - start[0]) * dx + (point[1] - start[1]) * dz) / length_sq))
    closest = [start[0] + t * dx, start[1] + t * dz]
    return math.hypot(point[0] - closest[0], point[1] - closest[1])


def _stability_margin(point: list[float], hull: list[list[float]], support_radius: float) -> float:
    if not hull:
        return -support_radius
    if len(hull) == 1:
        return support_radius - math.hypot(point[0] - hull[0][0], point[1] - hull[0][1])
    if len(hull) == 2:
        return support_radius - _distance_to_segment(point, hull[0], hull[1])
    distances = [
        _distance_to_segment(point, hull[index], hull[(index + 1) % len(hull)])
        for index in range(len(hull))
    ]
    inside = True
    for index in range(len(hull)):
        a, b = hull[index], hull[(index + 1) % len(hull)]
        cross = (b[0] - a[0]) * (point[1] - a[1]) - (b[1] - a[1]) * (point[0] - a[0])
        if cross < -1e-9:
            inside = False
            break
    nearest = min(distances)
    return nearest if inside else -nearest


def _closest_point_on_hull(point: list[float], hull: list[list[float]]) -> list[float]:
    if len(hull) == 1:
        return list(hull[0])
    candidates = []
    edge_count = len(hull) if len(hull) > 2 else 1
    for index in range(edge_count):
        start = hull[index]
        end = hull[(index + 1) % len(hull)]
        dx, dz = end[0] - start[0], end[1] - start[1]
        length_sq = dx * dx + dz * dz
        t = 0.0 if length_sq <= 1e-16 else max(
            0.0, min(1.0, (
                (point[0] - start[0]) * dx + (point[1] - start[1]) * dz
            ) / length_sq)
        )
        candidates.append([start[0] + t * dx, start[1] + t * dz])
    return min(
        candidates,
        key=lambda candidate: math.hypot(candidate[0] - point[0], candidate[1] - point[1]),
    )


def configure_body_balance(
    db: Session, *, entity_id: str, simulation_id: str, rig_id: str,
    segments: list[dict], support_joint_names: list[str],
    contact_tolerance_m: float = 0.04, support_radius_m: float = 0.05,
) -> dict:
    session = db.scalar(select(SimulationSessionRecord).where(
        SimulationSessionRecord.simulation_id == simulation_id,
        SimulationSessionRecord.entity_id == entity_id,
    ).with_for_update())
    if session is None or session.status != "running":
        raise BodyBalanceError("A running simulation owned by this life is required")
    rig = db.scalar(select(BodyRigRecord).where(
        BodyRigRecord.rig_id == rig_id,
        BodyRigRecord.simulation_id == simulation_id,
        BodyRigRecord.entity_id == entity_id,
    ))
    if rig is None:
        raise BodyBalanceError("Body rig not found for this life and simulation")
    joint_names = {joint["name"] for joint in rig.hierarchy}
    if not isinstance(segments, list) or not 1 <= len(segments) <= rig.joint_count:
        raise BodyBalanceError("segments must contain 1 to joint_count mass entries")
    normalized_segments = []
    seen = set()
    total_mass = 0.0
    for segment in segments:
        if not isinstance(segment, dict):
            raise BodyBalanceError("Each mass segment must be an object")
        name = segment.get("joint_name")
        if not isinstance(name, str) or name not in joint_names or name in seen:
            raise BodyBalanceError("Mass segments must reference unique joints in this rig")
        mass = segment.get("mass_kg")
        if isinstance(mass, bool) or not isinstance(mass, (int, float)) or not math.isfinite(float(mass)) or not 0.001 <= float(mass) <= 1000:
            raise BodyBalanceError("Segment mass must be finite and between 0.001 and 1000 kg")
        offset = _finite_vector(segment.get("local_com_offset_m", [0, 0, 0]), 3, f"{name}.local_com_offset_m")
        if any(abs(value) > 5 for value in offset):
            raise BodyBalanceError("Segment center-of-mass offset exceeds 5 meters")
        seen.add(name)
        total_mass += float(mass)
        normalized_segments.append({
            "joint_name": name, "mass_kg": float(mass),
            "local_com_offset_m": offset,
        })
    if total_mass > 10000:
        raise BodyBalanceError("Total configured body mass exceeds 10000 kg")
    if not isinstance(support_joint_names, list) or not 1 <= len(support_joint_names) <= 16:
        raise BodyBalanceError("One to sixteen support joint names are required")
    if any(not isinstance(name, str) or name not in joint_names for name in support_joint_names):
        raise BodyBalanceError("Every support joint must exist in this rig")
    if len(set(support_joint_names)) != len(support_joint_names):
        raise BodyBalanceError("Support joint names must be unique")
    tolerance = contact_tolerance_m
    radius = support_radius_m
    if isinstance(tolerance, bool) or not isinstance(tolerance, (int, float)) or not math.isfinite(float(tolerance)) or not 0 <= tolerance <= 0.5:
        raise BodyBalanceError("contact_tolerance_m must be between 0 and 0.5")
    if isinstance(radius, bool) or not isinstance(radius, (int, float)) or not math.isfinite(float(radius)) or not 0.001 <= radius <= 2:
        raise BodyBalanceError("support_radius_m must be between 0.001 and 2")
    existing = db.scalar(select(BodyBalanceProfileRecord).where(
        BodyBalanceProfileRecord.rig_id == rig_id,
    ))
    if existing is not None:
        raise BodyBalanceError("Body balance profile already exists for this rig")
    profile = BodyBalanceProfileRecord(
        profile_id=str(uuid4()), rig_id=rig_id, simulation_id=simulation_id,
        entity_id=entity_id, segments=normalized_segments,
        support_joint_names=support_joint_names,
        contact_tolerance_m=float(tolerance), support_radius_m=float(radius),
        created_at=datetime.now(timezone.utc),
    )
    db.add(profile)
    db.commit()
    return {
        "profile_id": profile.profile_id, "rig_id": rig_id,
        "total_mass_kg": total_mass,
        "segment_count": len(normalized_segments),
        "support_joint_names": support_joint_names,
    }


def evaluate_body_balance(
    db: Session, *, entity_id: str, simulation_id: str, rig_id: str,
    commit: bool = True,
) -> dict:
    session = db.scalar(select(SimulationSessionRecord).where(
        SimulationSessionRecord.simulation_id == simulation_id,
        SimulationSessionRecord.entity_id == entity_id,
    ))
    if session is None or session.status != "running":
        raise BodyBalanceError("A running simulation owned by this life is required")
    profile = db.scalar(select(BodyBalanceProfileRecord).where(
        BodyBalanceProfileRecord.entity_id == entity_id,
        BodyBalanceProfileRecord.simulation_id == simulation_id,
        BodyBalanceProfileRecord.rig_id == rig_id,
    ))
    if profile is None:
        raise BodyBalanceError("Body balance profile is not configured for this rig")
    pose = db.scalar(select(BodyPoseRecord).where(
        BodyPoseRecord.entity_id == entity_id,
        BodyPoseRecord.simulation_id == simulation_id,
        BodyPoseRecord.rig_id == rig_id,
    ).order_by(BodyPoseRecord.revision.desc()).limit(1))
    if pose is None:
        raise BodyBalanceError("A persisted body pose is required for balance evaluation")
    transforms = {item["name"]: item for item in pose.global_transforms}
    total_mass = 0.0
    weighted = [0.0, 0.0, 0.0]
    for segment in profile.segments:
        transform = transforms.get(segment["joint_name"])
        if transform is None:
            raise BodyBalanceError("A configured mass segment is missing from the latest pose")
        # Local center-of-mass offsets live in the joint's local coordinate
        # frame. Apply the accumulated uniform scale before rotating into
        # world space, matching the attachment transform used by muscle dynamics.
        global_scale = float(transform.get("global_scale", 1.0))
        scaled_offset = [
            component * global_scale
            for component in segment["local_com_offset_m"]
        ]
        offset = _qrotate(transform["global_rotation_xyzw"], scaled_offset)
        center = [
            transform["global_position_m"][axis] + offset[axis]
            for axis in range(3)
        ]
        mass = segment["mass_kg"]
        total_mass += mass
        for axis in range(3):
            weighted[axis] += center[axis] * mass
    center_of_mass = [value / total_mass for value in weighted]
    world = session.world_state or {}
    ground_y = world.get("ground_plane_y_m", 0.0)
    if isinstance(ground_y, bool) or not isinstance(ground_y, (int, float)) or not math.isfinite(float(ground_y)):
        raise BodyBalanceError("ground_plane_y_m must be finite")
    contacts = []
    support_points = []
    for name in profile.support_joint_names:
        transform = transforms.get(name)
        if transform is None:
            continue
        position = transform["global_position_m"]
        if position[1] <= float(ground_y) + profile.contact_tolerance_m:
            point = [float(position[0]), float(position[2])]
            contacts.append({"joint_name": name, "position_xyz_m": position})
            support_points.append(point)
    hull = _convex_hull(support_points)
    margin = _stability_margin(
        [center_of_mass[0], center_of_mass[2]], hull, profile.support_radius_m,
    )
    stable = bool(contacts) and margin >= 0.0
    revision = int(db.scalar(select(func.max(BodyBalanceFrameRecord.revision)).where(
        BodyBalanceFrameRecord.profile_id == profile.profile_id,
    )) or 0) + 1
    frame = BodyBalanceFrameRecord(
        frame_id=str(uuid4()), profile_id=profile.profile_id, rig_id=rig_id,
        simulation_id=simulation_id, entity_id=entity_id, revision=revision,
        pose_revision=pose.revision, total_mass_kg=total_mass,
        center_of_mass_xyz_m=center_of_mass, support_contacts=contacts,
        support_hull_xz_m=hull, stability_margin_m=margin,
        stable=stable, created_at=datetime.now(timezone.utc),
    )
    db.add(frame)
    db.flush()
    if commit:
        db.commit()
    return {
        "rig_id": rig_id, "revision": revision,
        "pose_revision": pose.revision, "total_mass_kg": total_mass,
        "center_of_mass_xyz_m": center_of_mass,
        "support_contacts": contacts, "support_hull_xz_m": hull,
        "stability_margin_m": margin, "stable": stable,
        "balance_status": "sandbox_estimate_only",
    }



def propose_balance_correction(
    db: Session, *, entity_id: str, simulation_id: str, rig_id: str,
    control_joint_name: str, gain: float = 0.5,
    max_correction_rad: float = 0.2,
) -> dict:
    """Create a bounded, review-only joint rotation proposal from a fresh balance frame."""
    session = db.scalar(select(SimulationSessionRecord).where(
        SimulationSessionRecord.simulation_id == simulation_id,
        SimulationSessionRecord.entity_id == entity_id,
    ).with_for_update())
    if session is None or session.status != "running":
        raise BodyBalanceError("A running simulation owned by this life is required")
    profile = db.scalar(select(BodyBalanceProfileRecord).where(
        BodyBalanceProfileRecord.entity_id == entity_id,
        BodyBalanceProfileRecord.simulation_id == simulation_id,
        BodyBalanceProfileRecord.rig_id == rig_id,
    ))
    if profile is None:
        raise BodyBalanceError("Body balance profile is not configured for this rig")
    rig = db.scalar(select(BodyRigRecord).where(
        BodyRigRecord.entity_id == entity_id,
        BodyRigRecord.simulation_id == simulation_id,
        BodyRigRecord.rig_id == rig_id,
    ))
    if rig is None or control_joint_name not in {joint["name"] for joint in rig.hierarchy}:
        raise BodyBalanceError("control_joint_name must identify a joint in this rig")
    if isinstance(gain, bool) or not isinstance(gain, (int, float)) or not math.isfinite(float(gain)) or not 0 < gain <= 1:
        raise BodyBalanceError("gain must be finite and in (0, 1]")
    if isinstance(max_correction_rad, bool) or not isinstance(max_correction_rad, (int, float)) or not math.isfinite(float(max_correction_rad)) or not 0 < max_correction_rad <= 0.35:
        raise BodyBalanceError("max_correction_rad must be finite and in (0, 0.35]")
    pose = db.scalar(select(BodyPoseRecord).where(
        BodyPoseRecord.entity_id == entity_id,
        BodyPoseRecord.simulation_id == simulation_id,
        BodyPoseRecord.rig_id == rig_id,
    ).order_by(BodyPoseRecord.revision.desc()).limit(1))
    balance = db.scalar(select(BodyBalanceFrameRecord).where(
        BodyBalanceFrameRecord.entity_id == entity_id,
        BodyBalanceFrameRecord.simulation_id == simulation_id,
        BodyBalanceFrameRecord.rig_id == rig_id,
    ).order_by(BodyBalanceFrameRecord.revision.desc()).limit(1))
    if pose is None or balance is None:
        raise BodyBalanceError("A persisted pose and balance evaluation are required")
    if balance.pose_revision != pose.revision:
        raise BodyBalanceError("Balance evaluation is stale; evaluate the latest pose first")
    if balance.stable:
        return {
            "proposal_status": "no_correction_needed",
            "stable": True, "stability_margin_m": balance.stability_margin_m,
            "source_balance_revision": balance.revision,
            "source_pose_revision": pose.revision,
        }
    hull = balance.support_hull_xz_m
    if not hull:
        raise BodyBalanceError("No support contacts are available for a correction proposal")
    com = balance.center_of_mass_xyz_m
    point = [float(com[0]), float(com[2])]
    target = _closest_point_on_hull(point, hull)
    dx_to_support = target[0] - point[0]
    dz_to_support = target[1] - point[1]
    world = session.world_state or {}
    ground_y = float(world.get("ground_plane_y_m", 0.0))
    height = max(0.1, float(com[1]) - ground_y)
    raw_x = math.atan2(dz_to_support, height)
    raw_z = -math.atan2(dx_to_support, height)
    limit = float(max_correction_rad)
    correction = [
        max(-limit, min(limit, raw_x * float(gain))),
        0.0,
        max(-limit, min(limit, raw_z * float(gain))),
    ]
    rotation = _euler_xyz_to_quaternion(correction)
    revision = int(db.scalar(select(func.max(BalanceControlProposalRecord.revision)).where(
        BalanceControlProposalRecord.profile_id == profile.profile_id,
    )) or 0) + 1
    proposal = BalanceControlProposalRecord(
        proposal_id=str(uuid4()), profile_id=profile.profile_id,
        rig_id=rig_id, simulation_id=simulation_id, entity_id=entity_id,
        revision=revision, source_balance_revision=balance.revision,
        source_pose_revision=pose.revision, control_joint_name=control_joint_name,
        requested_rotation_xyzw=rotation, correction_rad_xyz=correction,
        stability_margin_before_m=balance.stability_margin_m,
        status="pending", created_at=datetime.now(timezone.utc),
    )
    db.add(proposal)
    db.commit()
    return {
        "proposal_id": proposal.proposal_id, "revision": revision,
        "proposal_status": "pending_human_review",
        "side_effects_allowed": False,
        "control_joint_name": control_joint_name,
        "requested_rotation_xyzw": rotation,
        "correction_rad_xyz": correction,
        "source_balance_revision": balance.revision,
        "source_pose_revision": pose.revision,
        "stability_margin_before_m": balance.stability_margin_m,
        "note": "Proposal only; this function does not modify the body pose or execute an actuator.",
    }



def review_balance_correction(
    db: Session, *, entity_id: str, simulation_id: str, proposal_id: str,
    decision: str, reviewer_id: str, note: str | None = None,
) -> dict:
    """Approve or reject one proposal without changing the simulated body."""
    if decision not in {"approved", "rejected"}:
        raise BodyBalanceError("decision must be approved or rejected")
    if not isinstance(reviewer_id, str) or not reviewer_id.strip() or len(reviewer_id) > 128:
        raise BodyBalanceError("reviewer_id must be a non-empty identifier of at most 128 characters")
    if note is not None and (not isinstance(note, str) or len(note) > 2000):
        raise BodyBalanceError("review note must be text of at most 2000 characters")
    session = db.scalar(select(SimulationSessionRecord).where(
        SimulationSessionRecord.simulation_id == simulation_id,
        SimulationSessionRecord.entity_id == entity_id,
    ).with_for_update())
    if session is None or session.status != "running":
        raise BodyBalanceError("A running simulation owned by this life is required")
    proposal = db.scalar(select(BalanceControlProposalRecord).where(
        BalanceControlProposalRecord.proposal_id == proposal_id,
        BalanceControlProposalRecord.entity_id == entity_id,
        BalanceControlProposalRecord.simulation_id == simulation_id,
    ).with_for_update())
    if proposal is None:
        raise BodyBalanceError("Balance correction proposal not found for this life")
    if proposal.status != "pending":
        raise BodyBalanceError("Only pending proposals can be reviewed")
    latest_pose = db.scalar(select(BodyPoseRecord).where(
        BodyPoseRecord.entity_id == entity_id,
        BodyPoseRecord.simulation_id == simulation_id,
        BodyPoseRecord.rig_id == proposal.rig_id,
    ).order_by(BodyPoseRecord.revision.desc()).limit(1))
    latest_balance = db.scalar(select(BodyBalanceFrameRecord).where(
        BodyBalanceFrameRecord.entity_id == entity_id,
        BodyBalanceFrameRecord.simulation_id == simulation_id,
        BodyBalanceFrameRecord.rig_id == proposal.rig_id,
    ).order_by(BodyBalanceFrameRecord.revision.desc()).limit(1))
    if latest_pose is None or latest_balance is None:
        raise BodyBalanceError("The source pose or balance evaluation is no longer available")
    if latest_pose.revision != proposal.source_pose_revision or latest_balance.revision != proposal.source_balance_revision or latest_balance.pose_revision != latest_pose.revision:
        raise BodyBalanceError("Balance correction proposal is stale and must be regenerated")
    proposal.status = decision
    proposal.reviewed_by = reviewer_id.strip()
    proposal.review_note = note
    proposal.reviewed_at = datetime.now(timezone.utc)
    db.commit()
    return {
        "proposal_id": proposal.proposal_id, "status": proposal.status,
        "reviewed_by": proposal.reviewed_by,
        "reviewed_at": proposal.reviewed_at.isoformat(),
        "side_effects_allowed": False,
        "note": "Review records approval only; body pose remains unchanged until a separate sandbox execution call.",
    }


def execute_approved_balance_correction(
    db: Session, *, entity_id: str, simulation_id: str, proposal_id: str,
) -> dict:
    """Apply one approved correction to the sandbox pose with optimistic revision checks."""
    session = db.scalar(select(SimulationSessionRecord).where(
        SimulationSessionRecord.simulation_id == simulation_id,
        SimulationSessionRecord.entity_id == entity_id,
    ).with_for_update())
    if session is None or session.status != "running":
        raise BodyBalanceError("A running simulation owned by this life is required")
    proposal = db.scalar(select(BalanceControlProposalRecord).where(
        BalanceControlProposalRecord.proposal_id == proposal_id,
        BalanceControlProposalRecord.entity_id == entity_id,
        BalanceControlProposalRecord.simulation_id == simulation_id,
    ).with_for_update())
    if proposal is None:
        raise BodyBalanceError("Balance correction proposal not found for this life")
    if proposal.status != "approved":
        raise BodyBalanceError("Only an approved, unexecuted proposal can be applied")
    pose = db.scalar(select(BodyPoseRecord).where(
        BodyPoseRecord.entity_id == entity_id,
        BodyPoseRecord.simulation_id == simulation_id,
        BodyPoseRecord.rig_id == proposal.rig_id,
    ).order_by(BodyPoseRecord.revision.desc()).limit(1))
    balance = db.scalar(select(BodyBalanceFrameRecord).where(
        BodyBalanceFrameRecord.entity_id == entity_id,
        BodyBalanceFrameRecord.simulation_id == simulation_id,
        BodyBalanceFrameRecord.rig_id == proposal.rig_id,
    ).order_by(BodyBalanceFrameRecord.revision.desc()).limit(1))
    if pose is None or balance is None:
        raise BodyBalanceError("The source pose or balance evaluation is no longer available")
    if pose.revision != proposal.source_pose_revision or balance.revision != proposal.source_balance_revision or balance.pose_revision != pose.revision:
        raise BodyBalanceError("Approved balance correction is stale; evaluate and propose again")
    rig = db.scalar(select(BodyRigRecord).where(
        BodyRigRecord.entity_id == entity_id,
        BodyRigRecord.simulation_id == simulation_id,
        BodyRigRecord.rig_id == proposal.rig_id,
    ))
    if rig is None or proposal.control_joint_name not in {joint["name"] for joint in rig.hierarchy}:
        raise BodyBalanceError("The proposal control joint is no longer available")
    current = dict(pose.requested_rotations or {})
    old_rotation = current.get(proposal.control_joint_name, [0.0, 0.0, 0.0, 1.0])
    combined = _normalize_quaternion(
        _qmul(old_rotation, proposal.requested_rotation_xyzw),
        "combined_balance_correction",
    )
    current[proposal.control_joint_name] = combined
    now = datetime.now(timezone.utc)
    proposal.status = "executed"
    proposal.executed_pose_revision = pose.revision + 1
    proposal.executed_at = now
    try:
        updated_pose = apply_body_pose(
            db, entity_id=entity_id, simulation_id=simulation_id,
            rig_id=proposal.rig_id, rotations=current,
            root_position_m=pose.root_position_m,
        )
        if updated_pose["revision"] != proposal.executed_pose_revision:
            raise BodyBalanceError("Unexpected body pose revision during correction execution")
    except Exception:
        db.rollback()
        raise
    balance_after = evaluate_body_balance(
        db, entity_id=entity_id, simulation_id=simulation_id,
        rig_id=proposal.rig_id,
    )
    margin_before = float(proposal.stability_margin_before_m)
    margin_after = float(balance_after["stability_margin_m"])
    return {
        "proposal_id": proposal.proposal_id,
        "status": proposal.status,
        "body_pose_revision": updated_pose["revision"],
        "control_joint_name": proposal.control_joint_name,
        "limit_hits": updated_pose["limit_hits"],
        "stability_margin_before_m": margin_before,
        "stability_margin_after_m": margin_after,
        "stability_margin_improved": margin_after > margin_before,
        "post_execution_balance_revision": balance_after["revision"],
        "post_execution_stable": balance_after["stable"],
        "execution_status": "sandbox_pose_updated_and_remeasured",
        "external_actuators_connected": False,
    }



def evaluate_executed_balance_correction(
    db: Session, *, entity_id: str, simulation_id: str, proposal_id: str,
) -> dict:
    """Measure the new balance after an approved correction was applied in the sandbox."""
    proposal = db.scalar(select(BalanceControlProposalRecord).where(
        BalanceControlProposalRecord.proposal_id == proposal_id,
        BalanceControlProposalRecord.entity_id == entity_id,
        BalanceControlProposalRecord.simulation_id == simulation_id,
    ).with_for_update())
    if proposal is None:
        raise BodyBalanceError("Balance correction proposal not found for this life")
    if proposal.status != "executed" or proposal.executed_pose_revision is None:
        raise BodyBalanceError("Only an executed sandbox correction can be evaluated")
    if proposal.post_balance_revision is not None:
        return {
            "proposal_id": proposal.proposal_id,
            "post_balance_revision": proposal.post_balance_revision,
            "stability_margin_before_m": proposal.stability_margin_before_m,
            "stability_margin_after_m": proposal.stability_margin_after_m,
            "balance_improved": proposal.balance_improved,
            "evaluation_status": "already_evaluated",
        }
    latest_pose = db.scalar(select(BodyPoseRecord).where(
        BodyPoseRecord.entity_id == entity_id,
        BodyPoseRecord.simulation_id == simulation_id,
        BodyPoseRecord.rig_id == proposal.rig_id,
    ).order_by(BodyPoseRecord.revision.desc()).limit(1))
    if latest_pose is None or latest_pose.revision != proposal.executed_pose_revision:
        raise BodyBalanceError("The executed pose is no longer current; refusing an ambiguous outcome evaluation")
    latest_balance = db.scalar(select(BodyBalanceFrameRecord).where(
        BodyBalanceFrameRecord.entity_id == entity_id,
        BodyBalanceFrameRecord.simulation_id == simulation_id,
        BodyBalanceFrameRecord.rig_id == proposal.rig_id,
    ).order_by(BodyBalanceFrameRecord.revision.desc()).limit(1))
    if latest_balance is None or latest_balance.pose_revision != latest_pose.revision:
        evaluate_body_balance(
            db, entity_id=entity_id, simulation_id=simulation_id,
            rig_id=proposal.rig_id,
        )
        latest_balance = db.scalar(select(BodyBalanceFrameRecord).where(
            BodyBalanceFrameRecord.entity_id == entity_id,
            BodyBalanceFrameRecord.simulation_id == simulation_id,
            BodyBalanceFrameRecord.rig_id == proposal.rig_id,
        ).order_by(BodyBalanceFrameRecord.revision.desc()).limit(1))
    if latest_balance is None or latest_balance.pose_revision != latest_pose.revision:
        raise BodyBalanceError("Post-correction balance evaluation did not match the executed pose")
    improved = (
        latest_balance.stability_margin_m > proposal.stability_margin_before_m + 1e-6
        or (latest_balance.stable and proposal.stability_margin_before_m < 0)
    )
    proposal.post_balance_revision = latest_balance.revision
    proposal.stability_margin_after_m = latest_balance.stability_margin_m
    proposal.balance_improved = bool(improved)
    proposal.evaluation_note = (
        "Measured improvement in sandbox geometric stability margin."
        if improved else
        "No measurable improvement; do not assume the correction is beneficial."
    )
    db.commit()
    return {
        "proposal_id": proposal.proposal_id,
        "source_pose_revision": proposal.source_pose_revision,
        "executed_pose_revision": proposal.executed_pose_revision,
        "post_balance_revision": latest_balance.revision,
        "stability_margin_before_m": proposal.stability_margin_before_m,
        "stability_margin_after_m": latest_balance.stability_margin_m,
        "stable_after": latest_balance.stable,
        "balance_improved": bool(improved),
        "evaluation_status": "measured_sandbox_outcome",
    }
