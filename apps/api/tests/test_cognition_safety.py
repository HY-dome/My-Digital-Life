from datetime import datetime, timedelta, timezone

import pytest

from app.ai.cognition_safety import evaluate_cognition_action_safety


def base_context():
    return {
        "cognition_snapshot": {
            "life": {"status": "IDLE", "autonomy_enabled": False},
            "simulation_world": {"simulation_id": "sim-1"},
            "articulated_bodies": [{
                "rig_id": "rig-1",
                "body_perception": {
                    "observation_status": "available",
                    "observed_at": datetime.now(timezone.utc).isoformat(),
                    "pose_revision": 12,
                    "balance_observation": {
                        "status": "available",
                        "pose_revision": 12,
                        "stable": True,
                        "stability_margin_m": 0.03,
                    },
                },
            }],
        },
    }


def proposal(*actions):
    return {
        "role": "planner",
        "requires_human_review": True,
        "side_effects_allowed": False,
        "plan_steps": [{"action": action, "description": "", "parameters": {}} for action in actions],
    }


def test_observation_only_proposal_is_cleared_for_owner_review_not_execution():
    report = evaluate_cognition_action_safety(proposal("OBSERVE", "WAIT"), context=base_context())
    assert report["decision"] == "cleared_for_owner_review"
    assert report["plan_creation_authorized"] is True
    assert report["execution_authorized"] is False


def test_motion_proposal_requires_current_stable_body_and_balance_evidence():
    report = evaluate_cognition_action_safety(proposal("WALK"), context=base_context())
    assert report["decision"] == "cleared_for_owner_review"
    assert report["body_evidence"][0]["pose_revision"] == 12

    context = base_context()
    context["cognition_snapshot"]["articulated_bodies"][0]["body_perception"]["balance_observation"]["pose_revision"] = 11
    report = evaluate_cognition_action_safety(proposal("WALK"), context=context)
    assert report["decision"] == "needs_more_observation"
    assert "current_stable_body_observation_required" in report["missing_evidence"]


def test_motion_proposal_blocks_unstable_or_insufficient_balance():
    context = base_context()
    balance = context["cognition_snapshot"]["articulated_bodies"][0]["body_perception"]["balance_observation"]
    balance["stable"] = False
    report = evaluate_cognition_action_safety(proposal("STAND"), context=context)
    assert report["decision"] == "blocked"
    assert "body_balance_not_stable" in report["blockers"]

    context = base_context()
    context["cognition_snapshot"]["articulated_bodies"][0]["body_perception"]["balance_observation"]["stability_margin_m"] = 0.005
    report = evaluate_cognition_action_safety(proposal("WALK"), context=context)
    assert report["decision"] == "blocked"
    assert "insufficient_balance_margin" in report["blockers"]


@pytest.mark.parametrize(
    ("life", "reason"),
    [
        ({"status": "PAUSED", "autonomy_enabled": False}, "life_not_in_active_state"),
        ({"status": "IDLE", "autonomy_enabled": True}, "autonomy_must_remain_disabled"),
    ],
)
def test_cognition_gate_blocks_inactive_life_or_enabled_autonomy(life, reason):
    context = base_context()
    context["cognition_snapshot"]["life"] = life
    report = evaluate_cognition_action_safety(proposal("OBSERVE"), context=context)
    assert report["decision"] == "blocked"
    assert reason in report["blockers"]


def test_cognition_gate_blocks_unsupported_actions_and_contract_bypass():
    plan = proposal("TELEPORT")
    report = evaluate_cognition_action_safety(plan, context=base_context())
    assert report["decision"] == "blocked"
    assert "unsupported_action:TELEPORT" in report["blockers"]

    plan["side_effects_allowed"] = True
    report = evaluate_cognition_action_safety(plan, context=base_context())
    assert "proposal_must_not_allow_side_effects" in report["blockers"]


def test_missing_context_fails_closed_for_motion():
    report = evaluate_cognition_action_safety(proposal("WAVE"), context={})
    assert report["decision"] == "needs_more_observation"
    assert report["execution_authorized"] is False
    assert report["plan_creation_authorized"] is False


def test_empty_planner_proposal_cannot_clear_plan_creation():
    report = evaluate_cognition_action_safety(proposal(), context=base_context())
    assert report["decision"] == "blocked"
    assert "planner_proposal_has_no_steps" in report["blockers"]
    assert report["plan_creation_authorized"] is False


def test_cognition_gate_rejects_non_finite_or_overflowing_balance_margin():
    context = base_context()
    context["cognition_snapshot"]["articulated_bodies"][0]["body_perception"]["balance_observation"]["stability_margin_m"] = 10 ** 10000
    report = evaluate_cognition_action_safety(proposal("WALK"), context=context)
    assert report["decision"] == "needs_more_observation"
    assert "valid_balance_margin_required" in report["missing_evidence"]


@pytest.mark.parametrize("revision", [True, False, -1, 1.5, "12", None])
def test_motion_gate_rejects_invalid_pose_revision_types_and_values(revision):
    context = base_context()
    perception = context["cognition_snapshot"]["articulated_bodies"][0]["body_perception"]
    perception["pose_revision"] = revision
    perception["balance_observation"]["pose_revision"] = revision
    report = evaluate_cognition_action_safety(proposal("WALK"), context=context)
    assert report["decision"] == "needs_more_observation"
    assert "current_stable_body_observation_required" in report["missing_evidence"]
    assert report["body_evidence"] == []


@pytest.mark.parametrize("revision", [True, False, -1, 12.0, "12", None])
def test_motion_gate_rejects_invalid_balance_revision(revision):
    context = base_context()
    context["cognition_snapshot"]["articulated_bodies"][0]["body_perception"]["balance_observation"]["pose_revision"] = revision
    report = evaluate_cognition_action_safety(proposal("WALK"), context=context)
    assert report["decision"] == "needs_more_observation"
    assert "current_stable_body_observation_required" in report["missing_evidence"]
    assert report["body_evidence"] == []

@pytest.mark.parametrize(
    "observed_at",
    [
        None,
        "not-a-timestamp",
        "2020-01-01T00:00:00",
        "2099-01-01T00:00:00+00:00",
    ],
)
def test_motion_gate_requires_valid_timezone_aware_non_future_observation(observed_at):
    context = base_context()
    context["cognition_snapshot"]["articulated_bodies"][0]["body_perception"]["observed_at"] = observed_at
    report = evaluate_cognition_action_safety(proposal("WALK"), context=context)
    assert report["decision"] == "needs_more_observation"
    assert "fresh_body_observation_required" in report["missing_evidence"]
    assert report["body_evidence"] == []


def test_motion_gate_rejects_body_observation_older_than_sixty_seconds():
    now = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
    context = base_context()
    context["cognition_snapshot"]["articulated_bodies"][0]["body_perception"]["observed_at"] = (
        now - timedelta(seconds=61)
    ).isoformat()
    report = evaluate_cognition_action_safety(proposal("WALK"), context=context, now=now)
    assert report["decision"] == "needs_more_observation"
    assert "fresh_body_observation_required" in report["missing_evidence"]
    assert report["body_evidence"] == []


def test_motion_gate_accepts_observation_at_sixty_second_boundary():
    now = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
    context = base_context()
    context["cognition_snapshot"]["articulated_bodies"][0]["body_perception"]["observed_at"] = (
        now - timedelta(seconds=60)
    ).isoformat()
    report = evaluate_cognition_action_safety(proposal("WALK"), context=context, now=now)
    assert report["decision"] == "cleared_for_owner_review"
    assert report["body_evidence"][0]["pose_revision"] == 12
