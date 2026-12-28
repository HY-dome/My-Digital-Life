import pytest

from app.ai.body_action_planner import (
    BodyActionPlanError, build_body_action_plan, verify_body_action_approval,
)


@pytest.fixture
def profiles():
    return [{"name": "flexor-a"}, {"name": "extensor-b"}]


def make_plan(profiles, **overrides):
    values = {
        "entity_id": "life-1", "simulation_id": "sim-1", "rig_id": "rig-1",
        "muscle_profiles": profiles, "excitations": {"flexor-a": 0.35},
        "expected_pose_revision": 4, "delta_seconds": 0.02, "steps": 10,
    }
    values.update(overrides)
    return build_body_action_plan(**values)


def test_plan_is_bounded_canonical_and_preview_only(profiles):
    plan = make_plan(profiles)
    assert plan["schema"] == "digital-life.body-action-plan.v1"
    assert plan["duration_seconds"] == 0.2
    assert plan["execution_status"] == "preview_only_requires_explicit_approval"
    assert plan["hardware_execution"] is False
    assert len(plan["plan_sha256"]) == 64


def test_plan_hash_is_deterministic(profiles):
    assert make_plan(profiles)["plan_sha256"] == make_plan(profiles)["plan_sha256"]


@pytest.mark.parametrize("value", [-0.01, 1.01, float("nan"), float("inf"), True])
def test_rejects_invalid_excitation(profiles, value):
    with pytest.raises(BodyActionPlanError):
        make_plan(profiles, excitations={"flexor-a": value})


def test_rejects_unknown_muscle(profiles):
    with pytest.raises(BodyActionPlanError, match="not configured"):
        make_plan(profiles, excitations={"unknown": 0.2})


@pytest.mark.parametrize("steps", [0, 21, True, 1.5])
def test_rejects_unbounded_step_count(profiles, steps):
    with pytest.raises(BodyActionPlanError):
        make_plan(profiles, steps=steps)


def test_rejects_long_or_invalid_timestep(profiles):
    with pytest.raises(BodyActionPlanError):
        make_plan(profiles, delta_seconds=0.051)


def test_approval_is_bound_to_exact_plan_and_revision(profiles):
    plan = make_plan(profiles)
    result = verify_body_action_approval(
        plan, approved_plan_sha256=plan["plan_sha256"], current_pose_revision=4,
        simulation_status="running", life_status="IDLE",
    )
    assert result["approved"] is True
    assert result["execution_authorized"] is False


def test_rejects_wrong_approval_hash(profiles):
    plan = make_plan(profiles)
    with pytest.raises(BodyActionPlanError, match="exact plan hash"):
        verify_body_action_approval(
            plan, approved_plan_sha256="0" * 64, current_pose_revision=4,
            simulation_status="running", life_status="IDLE",
        )


def test_rejects_stale_pose_and_paused_or_stopped_life(profiles):
    plan = make_plan(profiles)
    args = {"approved_plan_sha256": plan["plan_sha256"], "simulation_status": "running"}
    with pytest.raises(BodyActionPlanError, match="stale"):
        verify_body_action_approval(plan, current_pose_revision=5, life_status="IDLE", **args)
    with pytest.raises(BodyActionPlanError, match="active state"):
        verify_body_action_approval(plan, current_pose_revision=4, life_status="PAUSED", **args)

def test_rejects_plan_mutation_after_hashing(profiles):
    plan = make_plan(profiles)
    plan["excitations"]["flexor-a"] = 1.0
    with pytest.raises(BodyActionPlanError, match="intact"):
        verify_body_action_approval(
            plan, approved_plan_sha256=plan["plan_sha256"], current_pose_revision=4,
            simulation_status="running", life_status="IDLE",
        )

def test_rejects_integer_values_that_overflow_float_conversion(profiles):
    with pytest.raises(BodyActionPlanError, match="finite number"):
        make_plan(profiles, excitations={"flexor-a": 10 ** 10000})


def test_goal_progress_contract_is_included_in_the_owner_approved_plan_hash(profiles):
    plan = make_plan(
        profiles,
        goal_id="goal-1",
        expected_goal_progress=0.25,
        goal_progress_delta=0.2,
    )
    assert plan["goal_progress"] == {
        "goal_id": "goal-1",
        "expected_progress": 0.25,
        "progress_delta": 0.2,
    }
    assert plan["plan_sha256"] == make_plan(
        profiles,
        goal_id="goal-1",
        expected_goal_progress=0.25,
        goal_progress_delta=0.2,
    )["plan_sha256"]
    assert plan["plan_sha256"] != make_plan(
        profiles,
        goal_id="goal-1",
        expected_goal_progress=0.25,
        goal_progress_delta=0.1,
    )["plan_sha256"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"goal_id": "goal-1"},
        {"goal_id": "goal-1", "expected_goal_progress": 0.2},
        {"goal_id": "", "expected_goal_progress": 0.2, "goal_progress_delta": 0.1},
        {"goal_id": "goal-1", "expected_goal_progress": 1.0, "goal_progress_delta": 0.1},
        {"goal_id": "goal-1", "expected_goal_progress": 0.2, "goal_progress_delta": 0.0},
        {"goal_id": "goal-1", "expected_goal_progress": 0.8, "goal_progress_delta": 0.3},
        {"goal_id": "goal-1", "expected_goal_progress": float("nan"), "goal_progress_delta": 0.1},
    ],
)
def test_rejects_invalid_goal_progress_contract(profiles, overrides):
    with pytest.raises(BodyActionPlanError):
        make_plan(profiles, **overrides)

