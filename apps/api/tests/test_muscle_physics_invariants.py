"""肌肉力与关节力矩的数值一致性边界测试；不代表人体生理校准。"""
import math

import pytest

from app.ai.muscle_dynamics import (
    MuscleDynamicsError,
    _compute_muscle_force_n,
    _force_velocity_factor,
    _muscle_torque_nm,
)


def test_isometric_reference_force_matches_activation_and_pennation_projection():
    force = _compute_muscle_force_n(
        activation=0.5,
        max_isometric_force_n=1000.0,
        force_length_factor=1.0,
        force_velocity_factor=1.0,
        pennation_angle_rad=0.0,
    )
    assert force == pytest.approx(500.0)


def test_force_is_scaled_by_pennation_cosine():
    force = _compute_muscle_force_n(
        activation=1.0,
        max_isometric_force_n=1000.0,
        force_length_factor=1.0,
        force_velocity_factor=1.0,
        pennation_angle_rad=math.pi / 3,
    )
    assert force == pytest.approx(500.0)


def test_force_is_zero_when_activation_or_force_length_factor_is_zero():
    common = {
        "max_isometric_force_n": 1000.0,
        "force_length_factor": 1.0,
        "force_velocity_factor": 1.0,
        "pennation_angle_rad": 0.0,
    }
    assert _compute_muscle_force_n(activation=0.0, **common) == 0.0
    assert _compute_muscle_force_n(
        activation=1.0, **{**common, "force_length_factor": 0.0}
    ) == 0.0


def test_torque_is_force_times_signed_moment_arm_and_scales_linearly():
    assert _muscle_torque_nm(500.0, 0.04) == pytest.approx(20.0)
    assert _muscle_torque_nm(1000.0, 0.04) == pytest.approx(40.0)
    assert _muscle_torque_nm(500.0, 0.08) == pytest.approx(40.0)


def test_force_velocity_multiplier_is_bounded_for_shortening_and_lengthening():
    values = [
        _force_velocity_factor(v, 0.1)
        for v in (-10.0, -1.0, 0.0, 0.1, 1.0, 10.0)
    ]
    assert all(math.isfinite(value) and 0.0 <= value <= 1.5 for value in values)
    assert _force_velocity_factor(0.0, 0.1) == pytest.approx(1.0)
    assert _force_velocity_factor(-100.0, 0.1) == 0.0
    assert _force_velocity_factor(100.0, 0.1) == pytest.approx(1.5)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"activation": 1.1, "max_isometric_force_n": 100.0, "force_length_factor": 1.0, "force_velocity_factor": 1.0, "pennation_angle_rad": 0.0},
        {"activation": 1.0, "max_isometric_force_n": 100.0, "force_length_factor": 1.1, "force_velocity_factor": 1.0, "pennation_angle_rad": 0.0},
        {"activation": 1.0, "max_isometric_force_n": 100.0, "force_length_factor": 1.0, "force_velocity_factor": 2.1, "pennation_angle_rad": 0.0},
    ],
)
def test_force_helper_rejects_out_of_range_inputs(kwargs):
    with pytest.raises(MuscleDynamicsError):
        _compute_muscle_force_n(**kwargs)


def test_torque_helper_rejects_negative_or_unbounded_inputs():
    with pytest.raises(MuscleDynamicsError):
        _muscle_torque_nm(-1.0, 0.04)
    with pytest.raises(MuscleDynamicsError):
        _muscle_torque_nm(10.0, 2.01)


def test_geometric_scale_moment_arm_above_fixed_profile_limit_remains_supported():
    # A geometric arm is derived from the current rig's coordinate scale;
    # this checks the numeric bridge only, not anatomical plausibility.
    assert _muscle_torque_nm(10.0, 0.5) == pytest.approx(5.0)
    assert _muscle_torque_nm(10.0, -0.5) == pytest.approx(-5.0)
