import pytest

from app.ai.mhr_action_requirements import (
    MHR_ACTION_REQUIREMENTS_VERSION,
    MhrActionRequirementError,
    resolve_mhr_action_requirement,
    verify_mhr_action_requirement_coverage,
)


def test_default_server_action_manifest_is_versioned_but_has_no_unreviewed_actions():
    plan = {
        "schema": "digital-life.body-action-plan.v1",
        "control": "muscle_excitation",
        "excitations": {"biceps": 0.5},
    }
    with pytest.raises(MhrActionRequirementError, match="尚未配置动作"):
        resolve_mhr_action_requirement(plan)
    assert MHR_ACTION_REQUIREMENTS_VERSION == "mhr-action-requirements-v1"


def test_action_requirement_rejects_client_plan_without_server_schema():
    with pytest.raises(MhrActionRequirementError, match="无效的服务端动作计划"):
        resolve_mhr_action_requirement({"control": "walk", "required_joint_names": ["hip"]})


def test_resolved_requirement_requires_verified_mapping_and_calibrated_muscles():
    registry = {
        "muscle_excitation": {
            "required_source_body_names": ("left_thigh",),
            "required_muscle_names": ("quadriceps",),
        }
    }
    plan = {
        "schema": "digital-life.body-action-plan.v1",
        "control": "muscle_excitation",
        "excitations": {"quadriceps": 0.6},
    }
    requirement = resolve_mhr_action_requirement(plan, registry=registry)
    document = {"mappings": [{
        "sourceBodyName": "left_thigh",
        "targetMhrJointName": "left_hip",
        "evidence": {"status": "verified"},
        "validationStatus": "passed",
    }]}
    profiles = {
        "quadriceps": {
            "calibration_status": "validated",
            "parameter_source_type": "measured",
        }
    }
    verify_mhr_action_requirement_coverage(
        requirement, mapping_document=document, action_plan=plan,
        muscle_profiles=profiles, rig_joint_names={"left_hip"},
    )


@pytest.mark.parametrize("mapping", [
    {"sourceBodyName": "left_thigh", "targetMhrJointName": "left_hip",
     "evidence": {"status": "unverified"}, "validationStatus": "passed"},
    {"sourceBodyName": "left_thigh", "targetMhrJointName": "missing_joint",
     "evidence": {"status": "verified"}, "validationStatus": "passed"},
    {"sourceBodyName": "left_thigh", "targetMhrJointName": "left_hip",
     "evidence": {"status": "verified"}, "validationStatus": "pending"},
])
def test_action_requirement_rejects_unverified_or_unavailable_joint_mapping(mapping):
    registry = {
        "muscle_excitation": {
            "required_source_body_names": ("left_thigh",),
            "required_muscle_names": ("quadriceps",),
        }
    }
    plan = {
        "schema": "digital-life.body-action-plan.v1",
        "control": "muscle_excitation",
        "excitations": {"quadriceps": 0.6},
    }
    requirement = resolve_mhr_action_requirement(plan, registry=registry)
    with pytest.raises(MhrActionRequirementError):
        verify_mhr_action_requirement_coverage(
            requirement, mapping_document={"mappings": [mapping]}, action_plan=plan,
            muscle_profiles={"quadriceps": {"calibration_status": "validated", "parameter_source_type": "measured"}},
            rig_joint_names={"left_hip"},
        )


def test_action_requirement_rejects_muscle_without_independent_calibration():
    registry = {
        "muscle_excitation": {
            "required_source_body_names": ("left_thigh",),
            "required_muscle_names": ("quadriceps",),
        }
    }
    plan = {
        "schema": "digital-life.body-action-plan.v1",
        "control": "muscle_excitation",
        "excitations": {"quadriceps": 0.6},
    }
    requirement = resolve_mhr_action_requirement(plan, registry=registry)
    with pytest.raises(MhrActionRequirementError, match="独立参数校准"):
        verify_mhr_action_requirement_coverage(
            requirement,
            mapping_document={"mappings": [{
                "sourceBodyName": "left_thigh", "targetMhrJointName": "left_hip",
                "evidence": {"status": "verified"}, "validationStatus": "passed",
            }]},
            action_plan=plan,
            muscle_profiles={"quadriceps": {
                "calibration_status": "pending_review", "parameter_source_type": "measured",
            }},
            rig_joint_names={"left_hip"},
        )
