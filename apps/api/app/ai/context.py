"""为认知智能体组装确定性、可追溯来源的上下文。"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (DriveStateRecord, ExperienceFeedbackRecord, GoalRecord, LifeRecord, MemoryConsolidationCandidateRecord, SimulationSessionRecord, SimulationEventRecord, SimulationTickRecord, WorldObjectRecord, WorldObservationRecord, BodyRigRecord, BodyPoseRecord, MuscleProfileRecord, MuscleActivationFrameRecord, JointDynamicsProfileRecord, JointDynamicsFrameRecord, RigidBodyProfileRecord, RigidBodyFrameRecord, BodyBalanceProfileRecord, BodyBalanceFrameRecord, BalanceControlProposalRecord, BodyActionPlanRecord)
from .memory_retrieval import retrieve_hybrid_memories
from .body_state_freshness import (
    build_body_state_freshness_report,
    normalize_utc_datetime,
)


class CognitionContextError(ValueError):
    """当无法为某个生命实体安全组装上下文时抛出。"""


def build_cognition_context(
    db: Session,
    *,
    entity_id: str,
    objective: str,
    memory_limit: int = 8,
    goal_limit: int = 8,
    query_embedding: list[float] | None = None,
    embedding_provider: str | None = None,
    embedding_model: str | None = None,
) -> dict:
    """构建严格限定于单个生命实体的只读上下文快照。"""
    if not objective.strip() or len(objective) > 2000:
        raise CognitionContextError("Objective must contain 1 to 2000 characters")
    if not 1 <= memory_limit <= 12 or not 1 <= goal_limit <= 12:
        raise CognitionContextError("Context limits must be between 1 and 12")

    life = db.get(LifeRecord, entity_id)
    if life is None:
        raise CognitionContextError("Digital life not found")

    try:
        memory_retrieval = retrieve_hybrid_memories(
            db,
            entity_id=entity_id,
            objective=objective,
            limit=memory_limit,
            pool_limit=100,
            query_embedding=query_embedding,
            provider=embedding_provider,
            model=embedding_model,
        )
    except ValueError as exc:
        raise CognitionContextError(str(exc)) from exc
    relevant_memories = memory_retrieval["memories"]

    goals = db.scalars(
        select(GoalRecord).where(
            GoalRecord.entity_id == entity_id,
            GoalRecord.status.in_({"proposed", "active"}),
        ).order_by(GoalRecord.priority.desc(), GoalRecord.created_at.desc()).limit(goal_limit)
    ).all()

    pending_candidates = db.scalars(
        select(MemoryConsolidationCandidateRecord).where(
            MemoryConsolidationCandidateRecord.entity_id == entity_id,
            MemoryConsolidationCandidateRecord.status == "pending",
        ).order_by(MemoryConsolidationCandidateRecord.created_at.desc()).limit(8)
    ).all()
    recent_experiences = db.scalars(
        select(ExperienceFeedbackRecord).where(
            ExperienceFeedbackRecord.entity_id == entity_id,
        ).order_by(ExperienceFeedbackRecord.created_at.desc()).limit(8)
    ).all()
    # 优先选择最近更新的运行中场景；没有运行中场景时，回退到最近更新的场景。
    # 暂停场景仍包含有效的环境观察，不应因暂停而从认知上下文中消失。
    active_simulation = db.scalar(
        select(SimulationSessionRecord).where(
            SimulationSessionRecord.entity_id == entity_id,
            SimulationSessionRecord.status == "running",
        ).order_by(SimulationSessionRecord.updated_at.desc()).limit(1)
    )
    if active_simulation is None:
        active_simulation = db.scalar(
            select(SimulationSessionRecord).where(
                SimulationSessionRecord.entity_id == entity_id,
            ).order_by(SimulationSessionRecord.updated_at.desc()).limit(1)
        )
    world_objects = []
    world_observations = []
    world_events = []
    world_ticks = []
    body_states = []
    if active_simulation is not None:
        world_objects = db.scalars(
            select(WorldObjectRecord).where(
                WorldObjectRecord.entity_id == entity_id,
                WorldObjectRecord.simulation_id == active_simulation.simulation_id,
                WorldObjectRecord.is_active.is_(True),
            ).order_by(WorldObjectRecord.created_at.desc()).limit(20)
        ).all()
        world_observations = db.scalars(
            select(WorldObservationRecord).where(
                WorldObservationRecord.entity_id == entity_id,
                WorldObservationRecord.simulation_id == active_simulation.simulation_id,
            ).order_by(WorldObservationRecord.observed_at.desc()).limit(12)
        ).all()
        world_ticks = db.scalars(
            select(SimulationTickRecord).where(
                SimulationTickRecord.entity_id == entity_id,
                SimulationTickRecord.simulation_id == active_simulation.simulation_id,
            ).order_by(SimulationTickRecord.tick_index.desc()).limit(5)
        ).all()
        body_rigs = db.scalars(
            select(BodyRigRecord).where(
                BodyRigRecord.entity_id == entity_id,
                BodyRigRecord.simulation_id == active_simulation.simulation_id,
            ).order_by(BodyRigRecord.created_at.desc()).limit(5)
        ).all()
        for rig in body_rigs:
            latest_pose = db.scalar(
                select(BodyPoseRecord).where(
                    BodyPoseRecord.entity_id == entity_id,
                    BodyPoseRecord.simulation_id == active_simulation.simulation_id,
                    BodyPoseRecord.rig_id == rig.rig_id,
                ).order_by(BodyPoseRecord.revision.desc()).limit(1)
            )
            muscle_states = []
            muscle_frame_timestamps = []
            muscle_frame_revisions = []
            muscle_profiles = db.scalars(
                select(MuscleProfileRecord).where(
                    MuscleProfileRecord.entity_id == entity_id,
                    MuscleProfileRecord.rig_id == rig.rig_id,
                ).order_by(MuscleProfileRecord.name).limit(64)
            ).all()
            for profile in muscle_profiles:
                latest_frame = db.scalar(
                    select(MuscleActivationFrameRecord).where(
                        MuscleActivationFrameRecord.entity_id == entity_id,
                        MuscleActivationFrameRecord.rig_id == rig.rig_id,
                        MuscleActivationFrameRecord.muscle_id == profile.muscle_id,
                    ).order_by(MuscleActivationFrameRecord.revision.desc()).limit(1)
                )
                if latest_frame is not None:
                    muscle_frame_timestamps.append(latest_frame.created_at)
                    muscle_frame_revisions.append(latest_frame.revision)
                muscle_states.append({
                    "muscle_id": profile.muscle_id, "name": profile.name,
                    "target_joint": profile.target_joint,
                    "latest_activation_revision": latest_frame.revision if latest_frame else 0,
                    "activation": latest_frame.activation if latest_frame else None,
                    "force_n": latest_frame.force_n if latest_frame else None,
                    "torque_nm": latest_frame.torque_nm if latest_frame else None,
                })
            joint_states = []
            joint_frame_timestamps = []
            joint_frame_revisions = []
            joint_profiles = db.scalars(
                select(JointDynamicsProfileRecord).where(
                    JointDynamicsProfileRecord.entity_id == entity_id,
                    JointDynamicsProfileRecord.rig_id == rig.rig_id,
                ).order_by(JointDynamicsProfileRecord.joint_name).limit(128)
            ).all()
            for joint_profile in joint_profiles:
                latest_joint_frame = db.scalar(
                    select(JointDynamicsFrameRecord).where(
                        JointDynamicsFrameRecord.entity_id == entity_id,
                        JointDynamicsFrameRecord.rig_id == rig.rig_id,
                        JointDynamicsFrameRecord.profile_id == joint_profile.profile_id,
                    ).order_by(JointDynamicsFrameRecord.revision.desc()).limit(1)
                )
                if latest_joint_frame is not None:
                    joint_frame_timestamps.append(latest_joint_frame.created_at)
                    joint_frame_revisions.append(latest_joint_frame.revision)
                joint_states.append({
                    "joint_name": joint_profile.joint_name,
                    "latest_dynamics_revision": latest_joint_frame.revision if latest_joint_frame else 0,
                    "angle_xyz_rad": latest_joint_frame.angle_xyz_rad if latest_joint_frame else [0.0, 0.0, 0.0],
                    "angular_velocity_xyz_rad_s": latest_joint_frame.angular_velocity_xyz_rad_s if latest_joint_frame else [0.0, 0.0, 0.0],
                    "applied_torque_nm": latest_joint_frame.applied_torque_nm if latest_joint_frame else [0.0, 0.0, 0.0],
                })
            rigid_profile = db.scalar(select(RigidBodyProfileRecord).where(
                RigidBodyProfileRecord.entity_id == entity_id,
                RigidBodyProfileRecord.simulation_id == active_simulation.simulation_id,
                RigidBodyProfileRecord.rig_id == rig.rig_id,
            ))
            rigid_frame = db.scalar(select(RigidBodyFrameRecord).where(
                RigidBodyFrameRecord.entity_id == entity_id,
                RigidBodyFrameRecord.simulation_id == active_simulation.simulation_id,
                RigidBodyFrameRecord.rig_id == rig.rig_id,
            ).order_by(RigidBodyFrameRecord.revision.desc()).limit(1))
            rigid_body_state = None
            if rigid_profile is not None:
                rigid_body_state = {
                    "mass_kg": rigid_profile.mass_kg,
                    "collision_radius_m": rigid_profile.collision_radius_m,
                    "latest_revision": rigid_frame.revision if rigid_frame else 0,
                    "position_xyz_m": rigid_frame.position_xyz_m if rigid_frame else (latest_pose.root_position_m if latest_pose else [0.0, 0.0, 0.0]),
                    "velocity_xyz_m_s": rigid_frame.velocity_xyz_m_s if rigid_frame else [0.0, 0.0, 0.0],
                    "contact_ground": rigid_frame.contact_ground if rigid_frame else False,
                    "normal_impulse_ns": rigid_frame.normal_impulse_ns if rigid_frame else 0.0,
                }
            balance_profile = db.scalar(select(BodyBalanceProfileRecord).where(
                BodyBalanceProfileRecord.entity_id == entity_id,
                BodyBalanceProfileRecord.simulation_id == active_simulation.simulation_id,
                BodyBalanceProfileRecord.rig_id == rig.rig_id,
            ))
            balance_frame = db.scalar(select(BodyBalanceFrameRecord).where(
                BodyBalanceFrameRecord.entity_id == entity_id,
                BodyBalanceFrameRecord.simulation_id == active_simulation.simulation_id,
                BodyBalanceFrameRecord.rig_id == rig.rig_id,
            ).order_by(BodyBalanceFrameRecord.revision.desc()).limit(1))
            balance_state = None
            if balance_profile is not None:
                balance_state = {
                    "latest_revision": balance_frame.revision if balance_frame else 0,
                    "center_of_mass_xyz_m": balance_frame.center_of_mass_xyz_m if balance_frame else None,
                    "support_contacts": balance_frame.support_contacts if balance_frame else [],
                    "stability_margin_m": balance_frame.stability_margin_m if balance_frame else None,
                    "stable": balance_frame.stable if balance_frame else None,
                }
            balance_proposal = db.scalar(select(BalanceControlProposalRecord).where(
                BalanceControlProposalRecord.entity_id == entity_id,
                BalanceControlProposalRecord.simulation_id == active_simulation.simulation_id,
                BalanceControlProposalRecord.rig_id == rig.rig_id,
            ).order_by(BalanceControlProposalRecord.revision.desc()).limit(1))
            balance_proposal_state = None
            if balance_proposal is not None:
                balance_proposal_state = {
                    "proposal_id": balance_proposal.proposal_id,
                    "revision": balance_proposal.revision,
                    "status": balance_proposal.status,
                    "control_joint_name": balance_proposal.control_joint_name,
                    "correction_rad_xyz": balance_proposal.correction_rad_xyz,
                    "source_balance_revision": balance_proposal.source_balance_revision,
                    "source_pose_revision": balance_proposal.source_pose_revision,
                    "reviewed_by": balance_proposal.reviewed_by,
                    "reviewed_at": balance_proposal.reviewed_at.isoformat() if balance_proposal.reviewed_at else None,
                    "executed_pose_revision": balance_proposal.executed_pose_revision,
                    "executed_at": balance_proposal.executed_at.isoformat() if balance_proposal.executed_at else None,
                    "post_balance_revision": balance_proposal.post_balance_revision,
                    "stability_margin_after_m": balance_proposal.stability_margin_after_m,
                    "balance_improved": balance_proposal.balance_improved,
                    "evaluation_note": balance_proposal.evaluation_note,
                }
            latest_action_plan = db.scalar(select(BodyActionPlanRecord).where(
                BodyActionPlanRecord.entity_id == entity_id,
                BodyActionPlanRecord.simulation_id == active_simulation.simulation_id,
                BodyActionPlanRecord.rig_id == rig.rig_id,
            ).order_by(BodyActionPlanRecord.created_at.desc()).limit(1))
            action_feedback = None
            if latest_action_plan is not None:
                action_feedback = {
                    "schema": "digital-life.body-action-feedback.v1",
                    "source": "persisted_owner_reviewed_sandbox_action",
                    "plan_id": latest_action_plan.plan_id,
                    "plan_sha256": latest_action_plan.plan_sha256,
                    "status": latest_action_plan.status,
                    "source_pose_revision": latest_action_plan.source_pose_revision,
                    "reviewed_by": latest_action_plan.reviewed_by,
                    "reviewed_at": latest_action_plan.reviewed_at.isoformat() if latest_action_plan.reviewed_at else None,
                    "executed_at": latest_action_plan.executed_at.isoformat() if latest_action_plan.executed_at else None,
                    "resulting_pose_revision": latest_action_plan.resulting_pose_revision,
                    "execution_result": latest_action_plan.execution_result,
                    "execution_step": latest_action_plan.execution_step,
                    "safety_review": latest_action_plan.safety_review,
                    "interpretation_limit": "A completed sandbox control step is not evidence of validated human movement or real-world task success. Running and paused plans are checkpointed partial execution, not completed actions; cancelled and failed plans preserve only their committed steps.",
                }
            pose_transforms = latest_pose.global_transforms if latest_pose else []
            observed_muscle_states = [item for item in muscle_states if item["latest_activation_revision"] > 0]
            observed_joint_states = [item for item in joint_states if item["latest_dynamics_revision"] > 0]
            mean_activation = (
                sum(item["activation"] for item in observed_muscle_states) / len(observed_muscle_states)
                if observed_muscle_states else None
            )
            max_muscle_force = max((item["force_n"] for item in observed_muscle_states), default=None)
            max_joint_speed = max((
                sum(component * component for component in item["angular_velocity_xyz_rad_s"]) ** 0.5
                for item in observed_joint_states
            ), default=None)
            def _latest_utc_timestamp(values):
                normalized = [normalize_utc_datetime(value) for value in values]
                return max((value for value in normalized if value is not None), default=None)

            freshness_report = build_body_state_freshness_report({
                "muscle": {
                    "recorded_at": _latest_utc_timestamp(muscle_frame_timestamps),
                    "revision": max(muscle_frame_revisions, default=None),
                    "source": "persisted_muscle_activation_frame",
                },
                "joint": {
                    "recorded_at": _latest_utc_timestamp(joint_frame_timestamps),
                    "revision": max(joint_frame_revisions, default=None),
                    "source": "persisted_joint_dynamics_frame",
                },
                "rigid_body": {
                    "recorded_at": rigid_frame.created_at if rigid_frame else None,
                    "revision": rigid_frame.revision if rigid_frame else None,
                    "source": "persisted_rigid_body_frame",
                },
                "balance": {
                    "recorded_at": balance_frame.created_at if balance_frame else None,
                    "revision": balance_frame.revision if balance_frame else None,
                    "source": "persisted_body_balance_frame",
                },
                "skeleton_pose": {
                    "recorded_at": latest_pose.created_at if latest_pose else None,
                    "revision": latest_pose.revision if latest_pose else None,
                    "source": "persisted_body_pose",
                },
            })
            body_perception = {
                "schema": "digital-life.body-perception.v1",
                "state_freshness": freshness_report,
                "source": "persisted_sandbox_body_state",
                "observation_status": "available" if latest_pose else "awaiting_pose",
                "pose_revision": latest_pose.revision if latest_pose else 0,
                "observed_at": latest_pose.created_at.isoformat() if latest_pose else None,
                "root_position_m": latest_pose.root_position_m if latest_pose else None,
                "joint_count": rig.joint_count,
                "joint_transforms": [
                    {
                        "name": item["name"],
                        "parent_index": item["parent_index"],
                        "position_m": item["global_position_m"],
                        "rotation_xyzw": item["global_rotation_xyzw"],
                    }
                    for item in pose_transforms
                ],
                "muscle_observation": {
                    "status": "available" if observed_muscle_states else ("configured_but_unobserved" if muscle_states else "not_configured"),
                    "observed_muscle_count": len(observed_muscle_states),
                    "configured_muscle_count": len(muscle_states),
                    "mean_activation": mean_activation,
                    "maximum_force_n": max_muscle_force,
                },
                "joint_dynamics_observation": {
                    "status": "available" if observed_joint_states else ("configured_but_unobserved" if joint_states else "not_configured"),
                    "observed_joint_count": len(observed_joint_states),
                    "configured_joint_count": len(joint_states),
                    "maximum_angular_speed_rad_s": max_joint_speed,
                },
                "balance_observation": {
                    "status": "available" if balance_frame is not None else ("configured_but_unobserved" if balance_profile else "not_configured"),
                    "pose_revision": balance_frame.pose_revision if balance_frame else None,
                    "stable": balance_frame.stable if balance_frame else None,
                    "stability_margin_m": balance_frame.stability_margin_m if balance_frame else None,
                    "center_of_mass_xyz_m": balance_frame.center_of_mass_xyz_m if balance_frame else None,
                },
                "rigid_body_observation": {
                    "status": "available" if rigid_frame is not None else ("configured_but_unobserved" if rigid_profile else "not_configured"),
                    "position_xyz_m": rigid_frame.position_xyz_m if rigid_frame else None,
                    "velocity_xyz_m_s": rigid_frame.velocity_xyz_m_s if rigid_frame else None,
                    "contact_ground": rigid_frame.contact_ground if rigid_frame else None,
                },
                "recent_action_feedback": action_feedback,
                "interpretation_limits": [
                    "Missing muscle or joint frames are not evidence of zero biological activity.",
                    "Balance is a configured sandbox estimate, not validated human balance.",
                    "Rigid-body contact is limited to the configured sandbox physics model.",
                ],
            }
            body_states.append({
                "body_perception": body_perception,
                "rig_id": rig.rig_id, "object_id": rig.object_id,
                "joint_count": rig.joint_count,
                "latest_pose_revision": latest_pose.revision if latest_pose else 0,
                "root_position_m": latest_pose.root_position_m if latest_pose else [0.0, 0.0, 0.0],
                "global_transforms": latest_pose.global_transforms if latest_pose else [],
                "joint_limit_hits": latest_pose.limit_hits if latest_pose else [],
                "muscles": muscle_states,
                "joint_dynamics": joint_states,
                "rigid_body": rigid_body_state,
                "balance": balance_state,
                "balance_control_proposal": balance_proposal_state,
                "recent_action_feedback": action_feedback,
            })
        world_events = db.scalars(
            select(SimulationEventRecord).where(
                SimulationEventRecord.entity_id == entity_id,
                SimulationEventRecord.simulation_id == active_simulation.simulation_id,
            ).order_by(SimulationEventRecord.created_at.desc()).limit(12)
        ).all()

    drives = db.get(DriveStateRecord, entity_id)
    drive_snapshot = {
        "energy_need": float(drives.energy_need) if drives else 0.2,
        "social_need": float(drives.social_need) if drives else 0.2,
        "safety_need": float(drives.safety_need) if drives else 0.1,
        "comfort_need": float(drives.comfort_need) if drives else 0.15,
        "curiosity_drive": float(drives.curiosity_drive) if drives else 0.5,
        "competence_drive": float(drives.competence_drive) if drives else 0.4,
        "revision": drives.revision if drives else 0,
    }

    return {
        "life": {
            "entity_id": life.entity_id,
            "status": life.status,
            "autonomy_enabled": life.autonomy_enabled,
            "execution_status": life.execution_status,
            "revision": life.revision,
        },
        "drives": drive_snapshot,
        "simulation_world": {
            "simulation_id": active_simulation.simulation_id if active_simulation else None,
            "scene_name": active_simulation.scene_name if active_simulation else None,
            "status": active_simulation.status if active_simulation else None,
            "updated_at": active_simulation.updated_at.isoformat() if active_simulation and active_simulation.updated_at else None,
            "seed": active_simulation.seed if active_simulation else None,
            "world_state": active_simulation.world_state if active_simulation else {},
            "objects": [
                {"object_id": item.object_id, "kind": item.kind, "name": item.name,
                 "properties": item.properties, "position": item.position,
                 "revision": item.revision, "is_visible": item.is_visible,
                 "last_observed_at": item.last_observed_at.isoformat() if item.last_observed_at else None,
                 "last_observation_confidence": item.last_observation_confidence}
                for item in world_objects
            ],
            "recent_observations": [
                {"observation_id": item.observation_id, "observation_type": item.observation_type,
                 "subject_object_id": item.subject_object_id, "payload": item.payload,
                 "observed_at": item.observed_at.isoformat()}
                for item in world_observations
            ],
            "recent_events": [
                {"event_id": item.event_id, "event_type": item.event_type, "status": item.status,
                 "observation_ids": item.observation_ids, "feedback_id": item.feedback_id}
                for item in world_events
            ],
            "recent_ticks": [
                {"tick_index": item.tick_index, "delta_seconds": item.delta_seconds,
                 "object_updates": item.object_updates, "collisions": item.collisions}
                for item in world_ticks
            ],
            "articulated_bodies": body_states,
        },
        "recent_simulated_experiences": [
            {
                "feedback_id": item.feedback_id,
                "event_type": item.event_type,
                "source": item.source,
                "evidence": item.evidence,
                "drive_before": item.drive_before,
                "drive_after": item.drive_after,
                "goal_id": item.goal_id,
                "goal_progress_before": item.goal_progress_before,
                "goal_progress_after": item.goal_progress_after,
                "rules_applied": item.rules_applied,
            }
            for item in recent_experiences
        ],
        "relevant_memories": relevant_memories,
        "candidate_goals": [
            {
                "goal_id": goal.goal_id,
                "title": goal.title,
                "category": goal.category,
                "priority": float(goal.priority),
                "status": goal.status,
                "progress": float(goal.progress),
            }
            for goal in goals
        ],
        "pending_memory_candidates": [
            {
                "candidate_id": item.candidate_id,
                "content": item.content,
                "source_memory_ids": item.source_memory_ids,
                "evidence_count": item.evidence_count,
                "confidence": float(item.confidence),
                "verification_state": "pending_review_not_a_fact",
            }
            for item in pending_candidates
        ],
        "provenance": {
            "memory_selection": memory_retrieval["retrieval"]["mode"],
            "memory_retrieval": memory_retrieval["retrieval"],
            "memory_candidate_limit": 100,
            "expired_and_archived_memories_excluded": True,
            "goal_statuses_included": ["proposed", "active"],
            "recent_experience_limit": 8,
            "simulation_world_observation_limit": 12,
            "simulation_world_object_limit": 20,
            "simulation_world_event_limit": 12,
            "simulation_world_tick_limit": 5,
            "articulated_body_limit": 5,
            "body_perception_is_derived_from_persisted_frames": True,
            "body_perception_never_interprets_missing_frames_as_zero": True,
            "running_simulation_preferred_paused_fallback": True,
            "active_simulation_only": active_simulation is None or active_simulation.status == "running",
            "selected_simulation_status": active_simulation.status if active_simulation else None,
            "selected_simulation_is_running": active_simulation is not None and active_simulation.status == "running",
            "simulation_context_policy": "latest_running_else_latest_updated",
            "database_reads_only": True,
            "pending_memory_candidates_are_not_asserted_facts": True,
        },
    }
