import pytest

from app.ai.body_action_safety import (
    BodyActionSafetyError, evaluate_body_action_safety, require_body_action_safety,
)


def safe_inputs():
    plan = {
        "expected_pose_revision": 8,
        "excitations": {"left_flexor": 0.2, "right_flexor": 0.15},
        "duration_seconds": 0.1,
    }
    balance = {
        "pose_revision": 8,
        "stable": True,
        "stability_margin_m": 0.04,
        "support_contacts": [{"joint_name": "left_foot"}, {"joint_name": "right_foot"}],
    }
    return plan, balance


def review(plan, balance, **overrides):
    values = {
        "life_status": "IDLE",
        "autonomy_enabled": False,
        "simulation_status": "running",
        "current_pose_revision": 8,
        "balance_frame": balance,
        "muscle_force_limits_n": {"left_flexor": 100.0, "right_flexor": 120.0},
        "body_state_freshness": {
            "schema": "digital-life.body-state-freshness.v1",
            "states": {
                "balance": {"fresh": True, "reason": "within_ttl"},
                "skeleton_pose": {"fresh": True, "reason": "within_ttl"},
            },
        },
    }
    values.update(overrides)
    return evaluate_body_action_safety(plan, **values)


def test_safety_gate_clears_bounded_plan_for_owner_review_only():
    plan, balance = safe_inputs()
    report = review(plan, balance)
    assert report["decision"] == "cleared_for_owner_review"
    assert report["execution_authorized"] is False
    assert report["hardware_execution"] is False
    assert report["safety_scope"] == "sandbox_only"
    assert report["real_world_safety_clearance"] is False
    assert "safety_report_is_sandbox_only_not_real_world_clearance" in report["warnings"]
    assert report["muscle_parameter_evidence"]["unverified_muscle_names"] == [
        "left_flexor", "right_flexor"
    ]
    require_body_action_safety(report)


def test_safety_gate_reports_source_classes_without_promoting_literature_to_calibrated():
    plan, balance = safe_inputs()
    report = review(
        plan,
        balance,
        muscle_parameter_provenance={
            "left_flexor": {"source_type": "literature", "calibration_status": "not_calibrated"},
            "right_flexor": {"source_type": "measured", "calibration_status": "pending_review"},
        },
    )
    evidence = report["muscle_parameter_evidence"]
    assert evidence["source_type_counts"] == {
        "assumed": 0, "literature": 1, "measured": 1, "unknown": 0
    }
    assert evidence["all_force_limits_independently_calibrated"] is False
    assert evidence["unverified_muscle_names"] == ["left_flexor", "right_flexor"]


def test_safety_gate_only_marks_independently_validated_parameter_status_as_verified():
    plan, balance = safe_inputs()
    report = review(
        plan,
        balance,
        muscle_parameter_provenance={
            "left_flexor": {"source_type": "measured", "calibration_status": "validated"},
            "right_flexor": {"source_type": "literature", "calibration_status": "validated"},
        },
    )
    assert report["muscle_parameter_evidence"]["unverified_muscle_names"] == []
    assert report["muscle_parameter_evidence"]["all_force_limits_independently_calibrated"] is True
    assert report["real_world_safety_clearance"] is False


@pytest.mark.parametrize(
    ("override", "reason"),
    [
        ({"life_status": "PAUSED"}, "life_not_in_active_state"),
        ({"autonomy_enabled": True}, "autonomy_must_be_disabled"),
        ({"simulation_status": "stopped"}, "simulation_not_running"),
        ({"current_pose_revision": 9}, "stale_pose_revision"),
        ({"balance_frame": None}, "fresh_balance_observation_required"),
    ],
)
def test_safety_gate_fails_closed_on_state_or_provenance(override, reason):
    plan, balance = safe_inputs()
    report = review(plan, balance, **override)
    assert report["decision"] == "rejected"
    assert reason in report["reasons"]
    with pytest.raises(BodyActionSafetyError):
        require_body_action_safety(report)


def test_safety_gate_rejects_unstable_or_stale_balance():
    plan, balance = safe_inputs()
    balance["stable"] = False
    balance["pose_revision"] = 7
    report = review(plan, balance)
    assert "body_balance_not_stable" in report["reasons"]
    assert "balance_observation_stale" in report["reasons"]


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("peak", 0.5, "peak_excitation_exceeds_safety_limit"),
        ("aggregate", 1.2, "aggregate_excitation_exceeds_safety_limit"),
        ("duration", 0.5, "action_duration_exceeds_safety_window"),
    ],
)
def test_safety_gate_rejects_excessive_action_load(field, value, reason):
    plan, balance = safe_inputs()
    if field == "peak":
        plan["excitations"] = {"left_flexor": value}
    elif field == "aggregate":
        plan["excitations"] = {"left_flexor": 0.6, "right_flexor": 0.6}
    else:
        plan["duration_seconds"] = value
    report = review(plan, balance)
    assert reason in report["reasons"]


def test_safety_gate_rejects_missing_force_profile():
    plan, balance = safe_inputs()
    report = review(plan, balance, muscle_force_limits_n={"left_flexor": 100.0})
    assert "muscle_profile_missing" in report["reasons"]


@pytest.mark.parametrize("revision", [True, False, -1, 1.5, "8", None])
def test_safety_gate_rejects_invalid_current_pose_revision(revision):
    plan, balance = safe_inputs()
    report = review(plan, balance, current_pose_revision=revision)
    assert report["decision"] == "rejected"
    assert "invalid_pose_revision" in report["reasons"]


@pytest.mark.parametrize("revision", [True, False, -1, 8.0, "8", None])
def test_safety_gate_rejects_invalid_expected_pose_revision(revision):
    plan, balance = safe_inputs()
    plan["expected_pose_revision"] = revision
    report = review(plan, balance)
    assert report["decision"] == "rejected"
    assert "invalid_expected_pose_revision" in report["reasons"]


@pytest.mark.parametrize("revision", [True, False, -1, 8.0, "8", None])
def test_safety_gate_rejects_invalid_balance_pose_revision(revision):
    plan, balance = safe_inputs()
    balance["pose_revision"] = revision
    report = review(plan, balance)
    assert report["decision"] == "rejected"
    assert "invalid_balance_pose_revision" in report["reasons"]


@pytest.mark.parametrize("excitation", [-0.01, True, float("nan"), float("inf"), 10 ** 400])
def test_safety_gate_rejects_negative_or_non_finite_excitation(excitation):
    plan, balance = safe_inputs()
    plan["excitations"] = {"left_flexor": excitation}
    report = review(plan, balance)
    assert report["decision"] == "rejected"
    assert "invalid_excitation_value" in report["reasons"]


@pytest.mark.parametrize("duration", [0, -0.1, True, float("nan"), float("inf"), 10 ** 400])
def test_safety_gate_rejects_non_positive_or_non_finite_duration(duration):
    plan, balance = safe_inputs()
    plan["duration_seconds"] = duration
    report = review(plan, balance)
    assert report["decision"] == "rejected"
    assert "invalid_action_duration" in report["reasons"]


@pytest.mark.parametrize("force_limit", [0, -1, True, float("nan"), float("inf"), 10 ** 400])
def test_safety_gate_rejects_invalid_force_limits_without_raising(force_limit):
    plan, balance = safe_inputs()
    report = review(plan, balance, muscle_force_limits_n={"left_flexor": force_limit, "right_flexor": 120.0})
    assert report["decision"] == "rejected"
    assert "invalid_muscle_force_limit" in report["reasons"]


def test_safety_gate_rejects_overflowing_balance_margin_without_raising():
    plan, balance = safe_inputs()
    balance["stability_margin_m"] = 10 ** 400
    report = review(plan, balance)
    assert report["decision"] == "rejected"
    assert "invalid_balance_margin" in report["reasons"]


def test_safety_gate_rejects_aggregate_excitation_overflow_without_non_finite_report():
    plan, balance = safe_inputs()
    plan["excitations"] = {"left_flexor": 1e308, "right_flexor": 1e308}
    report = review(plan, balance)
    assert report["decision"] == "rejected"
    assert "invalid_aggregate_excitation" in report["reasons"]
    assert report["metrics"]["aggregate_excitation"] is None


def test_safety_gate_requires_fresh_balance_and_skeleton_observations():
    plan, balance = safe_inputs()
    freshness = {
        "schema": "digital-life.body-state-freshness.v1",
        "states": {
            "balance": {"fresh": False, "reason": "observation_ttl_expired"},
            "skeleton_pose": {"fresh": True, "reason": "within_ttl"},
        },
    }
    report = review(plan, balance, body_state_freshness=freshness)
    assert report["decision"] == "rejected"
    assert "balance_observation_not_fresh" in report["reasons"]
    assert report["body_state_freshness"] == freshness


def test_safety_gate_rejects_missing_freshness_report():
    plan, balance = safe_inputs()
    report = review(plan, balance, body_state_freshness=None)
    assert report["decision"] == "rejected"
    assert "invalid_body_state_freshness_report" in report["reasons"]


def test_safety_gate_rejects_malformed_freshness_report():
    plan, balance = safe_inputs()
    report = review(plan, balance, body_state_freshness={"schema": "wrong", "states": {}})
    assert report["decision"] == "rejected"
    assert "invalid_body_state_freshness_report" in report["reasons"]
