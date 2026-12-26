import pytest
from fastapi.testclient import TestClient

from app.ai.body_kinematics import register_body_rig, apply_body_pose
from app.ai.body_balance import (
    BodyBalanceError, configure_body_balance, evaluate_body_balance, propose_balance_correction,
    review_balance_correction, execute_approved_balance_correction, evaluate_executed_balance_correction,
)
from app.ai.simulation_world import add_world_object, create_simulation
from app.database import SessionLocal
from app.main import app
from app.models import BodyBalanceFrameRecord, BodyPoseRecord


client = TestClient(app, headers={
    "Authorization": "Bearer ci-test-token-with-more-than-32-characters",
})


def create_life():
    response = client.post("/api/v1/life")
    assert response.status_code == 200
    return response.json()["entity_id"]


def make_balance_rig(entity_id, pelvis_scale=1.0):
    with SessionLocal() as db:
        simulation = create_simulation(
            db, entity_id=entity_id, scene_name="balance-test",
            seed=31, world_state={"ground_plane_y_m": 0.0},
        )
        agent = add_world_object(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            kind="agent", name="balance-body",
        )
        rig = register_body_rig(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            object_id=agent["object_id"], joints=[
                {"index": 0, "name": "pelvis", "parent_index": -1,
                 "local_position_m": [0, 1, 0], "local_rotation_xyzw": [0, 0, 0, 1],
                 "local_scale": pelvis_scale},
                {"index": 1, "name": "torso", "parent_index": 0,
                 "local_position_m": [0, 0.5, 0], "local_rotation_xyzw": [0, 0, 0, 1]},
                {"index": 2, "name": "left_foot", "parent_index": 0,
                 "local_position_m": [-0.5, -1, 0], "local_rotation_xyzw": [0, 0, 0, 1]},
                {"index": 3, "name": "right_foot", "parent_index": 0,
                 "local_position_m": [0.5, -1, 0], "local_rotation_xyzw": [0, 0, 0, 1]},
            ],
        )
        apply_body_pose(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], rotations={},
        )
        return simulation, rig


def test_center_of_mass_and_two_foot_support_polygon_are_evaluated():
    entity_id = create_life()
    simulation, rig = make_balance_rig(entity_id)
    with SessionLocal() as db:
        configure_body_balance(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"],
            segments=[
                {"joint_name": "pelvis", "mass_kg": 8, "local_com_offset_m": [0, 0, 0]},
                {"joint_name": "left_foot", "mass_kg": 1, "local_com_offset_m": [0, 0, 0]},
                {"joint_name": "right_foot", "mass_kg": 1, "local_com_offset_m": [0, 0, 0]},
            ],
            support_joint_names=["left_foot", "right_foot"],
            support_radius_m=0.05,
        )
        result = evaluate_body_balance(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"],
        )
        stored = db.query(BodyBalanceFrameRecord).filter_by(
            rig_id=rig["rig_id"], revision=1,
        ).one()
        from app.ai.context import build_cognition_context
        cognition = build_cognition_context(db, entity_id=entity_id, objective="Check whether the body is balanced")
    assert result["balance_status"] == "sandbox_estimate_only"
    assert result["total_mass_kg"] == pytest.approx(10)
    assert result["center_of_mass_xyz_m"] == pytest.approx([0, 0.8, 0])
    assert len(result["support_contacts"]) == 2
    assert result["support_hull_xz_m"] == [[-0.5, 0.0], [0.5, 0.0]]
    assert result["stability_margin_m"] == pytest.approx(0.05)
    assert result["stable"] is True
    assert stored.pose_revision == 1
    sensed_balance = cognition["simulation_world"]["articulated_bodies"][0]["balance"]
    assert sensed_balance["stable"] is True
    assert sensed_balance["center_of_mass_xyz_m"] == pytest.approx([0, 0.8, 0])



def test_center_of_mass_local_offset_respects_accumulated_joint_scale():
    entity_id = create_life()
    simulation, rig = make_balance_rig(entity_id, pelvis_scale=2.0)
    with SessionLocal() as db:
        configure_body_balance(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"],
            segments=[{
                "joint_name": "pelvis", "mass_kg": 10,
                "local_com_offset_m": [1, 0, 0],
            }],
            support_joint_names=["left_foot", "right_foot"],
        )
        result = evaluate_body_balance(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"],
        )
    # The pelvis origin is at x=0; a 1 m local offset at scale 2 is 2 m.
    assert result["center_of_mass_xyz_m"] == pytest.approx([2.0, 1.0, 0.0])
    assert result["stable"] is False

def test_center_of_mass_outside_support_region_is_unstable():
    entity_id = create_life()
    simulation, rig = make_balance_rig(entity_id)
    with SessionLocal() as db:
        configure_body_balance(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"],
            segments=[
                {"joint_name": "pelvis", "mass_kg": 8, "local_com_offset_m": [1, 0, 0]},
                {"joint_name": "left_foot", "mass_kg": 1},
                {"joint_name": "right_foot", "mass_kg": 1},
            ],
            support_joint_names=["left_foot", "right_foot"],
            support_radius_m=0.05,
        )
        result = evaluate_body_balance(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"],
        )
    assert result["center_of_mass_xyz_m"][0] == pytest.approx(0.8)
    assert result["stability_margin_m"] < 0
    assert result["stable"] is False


def test_balance_configuration_rejects_unknown_joints_and_cross_entity_access():
    entity_id = create_life()
    other_entity_id = create_life()
    simulation, rig = make_balance_rig(entity_id)
    other_simulation, _ = make_balance_rig(other_entity_id)
    with SessionLocal() as db:
        with pytest.raises(BodyBalanceError, match="unique joints"):
            configure_body_balance(
                db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
                rig_id=rig["rig_id"],
                segments=[
                    {"joint_name": "pelvis", "mass_kg": 5},
                    {"joint_name": "pelvis", "mass_kg": 5},
                ],
                support_joint_names=["left_foot"],
            )
        configure_body_balance(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"],
            segments=[{"joint_name": "pelvis", "mass_kg": 10}],
            support_joint_names=["left_foot"],
        )
        with pytest.raises(BodyBalanceError, match="not configured"):
            evaluate_body_balance(
                db, entity_id=other_entity_id,
                simulation_id=other_simulation["simulation_id"],
                rig_id=rig["rig_id"],
            )



def test_unstable_pose_generates_bounded_review_only_correction():
    entity_id = create_life()
    simulation, rig = make_balance_rig(entity_id)
    with SessionLocal() as db:
        configure_body_balance(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"],
            segments=[
                {"joint_name": "pelvis", "mass_kg": 8, "local_com_offset_m": [1, 0, 0]},
                {"joint_name": "left_foot", "mass_kg": 1},
                {"joint_name": "right_foot", "mass_kg": 1},
            ],
            support_joint_names=["left_foot", "right_foot"],
            support_radius_m=0.05,
        )
        evaluate_body_balance(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"],
        )
        before = db.query(BodyPoseRecord).filter_by(rig_id=rig["rig_id"]).one()
        proposal = propose_balance_correction(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], control_joint_name="torso",
            gain=0.5, max_correction_rad=0.2,
        )
        after = db.query(BodyPoseRecord).filter_by(rig_id=rig["rig_id"]).one()
        from app.models import BalanceControlProposalRecord
        stored = db.query(BalanceControlProposalRecord).filter_by(
            proposal_id=proposal["proposal_id"],
        ).one()
        from app.ai.context import build_cognition_context
        cognition = build_cognition_context(db, entity_id=entity_id, objective="Review the proposed balance correction")
    assert proposal["proposal_status"] == "pending_human_review"
    assert proposal["side_effects_allowed"] is False
    assert proposal["control_joint_name"] == "pelvis"
    assert abs(proposal["correction_rad_xyz"][2]) <= 0.2
    assert proposal["source_pose_revision"] == before.revision
    assert after.revision == before.revision
    assert stored.status == "pending"
    assert stored.source_balance_revision == 1
    sensed = cognition["simulation_world"]["articulated_bodies"][0]["balance_control_proposal"]
    assert sensed["proposal_id"] == proposal["proposal_id"]
    assert sensed["status"] == "pending"


def test_balance_correction_requires_fresh_balance_and_known_control_joint():
    entity_id = create_life()
    simulation, rig = make_balance_rig(entity_id)
    with SessionLocal() as db:
        configure_body_balance(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"],
            segments=[{"joint_name": "pelvis", "mass_kg": 10, "local_com_offset_m": [1, 0, 0]}],
            support_joint_names=["left_foot", "right_foot"],
        )
        evaluate_body_balance(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"],
        )
        apply_body_pose(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], rotations={"pelvis": [0, 0, 0.01, 0.99995]},
        )
        with pytest.raises(BodyBalanceError, match="stale"):
            propose_balance_correction(
                db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
                rig_id=rig["rig_id"], control_joint_name="pelvis",
            )
        evaluate_body_balance(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"],
        )
        with pytest.raises(BodyBalanceError, match="control_joint_name"):
            propose_balance_correction(
                db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
                rig_id=rig["rig_id"], control_joint_name="not-a-joint",
            )


def test_stable_body_returns_no_correction_proposal():
    entity_id = create_life()
    simulation, rig = make_balance_rig(entity_id)
    with SessionLocal() as db:
        configure_body_balance(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"],
            segments=[
                {"joint_name": "pelvis", "mass_kg": 8},
                {"joint_name": "left_foot", "mass_kg": 1},
                {"joint_name": "right_foot", "mass_kg": 1},
            ],
            support_joint_names=["left_foot", "right_foot"],
        )
        evaluate_body_balance(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"],
        )
        result = propose_balance_correction(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], control_joint_name="pelvis",
        )
    assert result["proposal_status"] == "no_correction_needed"
    assert result["stable"] is True



def _make_unstable_proposal(db, entity_id, simulation, rig):
    configure_body_balance(
        db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
        rig_id=rig["rig_id"],
        segments=[
            {"joint_name": "pelvis", "mass_kg": 8, "local_com_offset_m": [1, 0, 0]},
            {"joint_name": "left_foot", "mass_kg": 1},
            {"joint_name": "right_foot", "mass_kg": 1},
        ],
        support_joint_names=["left_foot", "right_foot"],
        support_radius_m=0.05,
    )
    evaluate_body_balance(
        db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
        rig_id=rig["rig_id"],
    )
    return propose_balance_correction(
        db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
        rig_id=rig["rig_id"], control_joint_name="pelvis",
    )


def test_review_and_explicit_execution_update_only_the_approved_sandbox_pose():
    from app.models import BalanceControlProposalRecord

    entity_id = create_life()
    simulation, rig = make_balance_rig(entity_id)
    with SessionLocal() as db:
        proposal = _make_unstable_proposal(db, entity_id, simulation, rig)
        before = db.query(BodyPoseRecord).filter_by(rig_id=rig["rig_id"]).one()
        reviewed = review_balance_correction(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            proposal_id=proposal["proposal_id"], decision="approved",
            reviewer_id="test-reviewer", note="Approved for sandbox-only evaluation",
        )
        still_before = db.query(BodyPoseRecord).filter_by(rig_id=rig["rig_id"]).one()
        result = execute_approved_balance_correction(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            proposal_id=proposal["proposal_id"],
        )
        outcome = evaluate_executed_balance_correction(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            proposal_id=proposal["proposal_id"],
        )
        repeated_outcome = evaluate_executed_balance_correction(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            proposal_id=proposal["proposal_id"],
        )
        after = db.query(BodyPoseRecord).filter_by(rig_id=rig["rig_id"]).order_by(
            BodyPoseRecord.revision.desc(),
        ).first()
        stored = db.query(BalanceControlProposalRecord).filter_by(
            proposal_id=proposal["proposal_id"],
        ).one()
        from app.ai.context import build_cognition_context
        cognition = build_cognition_context(
            db, entity_id=entity_id,
            objective="Inspect the result of the approved balance correction",
        )
        with pytest.raises(BodyBalanceError, match="approved, unexecuted"):
            execute_approved_balance_correction(
                db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
                proposal_id=proposal["proposal_id"],
            )
    assert reviewed["status"] == "approved"
    assert reviewed["side_effects_allowed"] is False
    assert still_before.revision == before.revision
    assert result["execution_status"] == "sandbox_pose_updated_and_remeasured"
    assert isinstance(result["stability_margin_after_m"], float)
    assert isinstance(result["stability_margin_improved"], bool)
    assert result["post_execution_balance_revision"] == 2
    assert result["external_actuators_connected"] is False
    assert result["body_pose_revision"] == before.revision + 1
    assert after.revision == before.revision + 1
    assert outcome["evaluation_status"] == "measured_sandbox_outcome"
    assert outcome["post_balance_revision"] == 2
    assert outcome["balance_improved"] is True
    assert repeated_outcome["evaluation_status"] == "already_evaluated"
    assert repeated_outcome["post_balance_revision"] == outcome["post_balance_revision"]
    assert stored.status == "executed"
    assert stored.executed_pose_revision == after.revision
    assert stored.reviewed_by == "test-reviewer"
    sensed_proposal = cognition["simulation_world"]["articulated_bodies"][0]["balance_control_proposal"]
    assert sensed_proposal["status"] == "executed"
    assert sensed_proposal["executed_pose_revision"] == after.revision
    assert sensed_proposal["executed_at"] is not None


def test_rejected_proposal_cannot_be_executed():
    entity_id = create_life()
    simulation, rig = make_balance_rig(entity_id)
    with SessionLocal() as db:
        proposal = _make_unstable_proposal(db, entity_id, simulation, rig)
        result = review_balance_correction(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            proposal_id=proposal["proposal_id"], decision="rejected",
            reviewer_id="test-reviewer", note="Unsafe correction",
        )
        assert result["status"] == "rejected"
        with pytest.raises(BodyBalanceError, match="approved, unexecuted"):
            execute_approved_balance_correction(
                db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
                proposal_id=proposal["proposal_id"],
            )


def test_approved_balance_correction_rejects_stale_pose_and_cross_entity_reads():
    entity_id = create_life()
    other_entity_id = create_life()
    simulation, rig = make_balance_rig(entity_id)
    other_simulation, _ = make_balance_rig(other_entity_id)
    with SessionLocal() as db:
        proposal = _make_unstable_proposal(db, entity_id, simulation, rig)
        review_balance_correction(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            proposal_id=proposal["proposal_id"], decision="approved",
            reviewer_id="test-reviewer",
        )
        apply_body_pose(
            db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
            rig_id=rig["rig_id"], rotations={"pelvis": [0, 0, 0.01, 0.99995]},
        )
        with pytest.raises(BodyBalanceError, match="stale"):
            execute_approved_balance_correction(
                db, entity_id=entity_id, simulation_id=simulation["simulation_id"],
                proposal_id=proposal["proposal_id"],
            )
        with pytest.raises(BodyBalanceError, match="not found"):
            review_balance_correction(
                db, entity_id=other_entity_id,
                simulation_id=other_simulation["simulation_id"],
                proposal_id=proposal["proposal_id"], decision="approved",
                reviewer_id="other-user",
            )
