import json

import pytest

from app.ai.mhr_mapping_document_schema import (
    MhrMappingDocumentValidationError,
    validate_mhr_mapping_review_document,
)


def valid_document():
    joints = []
    for index in range(127):
        joints.append({
            "index": index,
            "name": f"joint-{index}",
            "parent_index": -1 if index == 0 else 0,
            "parent_name": None if index == 0 else "joint-0",
            "position": [0.0, 0.0, 0.0],
            "quaternion": [0.0, 0.0, 0.0, 1.0],
            "scale": [1.0, 1.0, 1.0],
        })
    return {
        "schema_version": 1,
        "source_model": {
            "name": "MS-Human-700",
            "version": "fixture",
            "model_file": "model.xml",
            "commit": "a" * 40,
            "sha256": "b" * 64,
        },
        "source_reference_pose": "first_exported_keyframe_requires_review",
        "target_rig": {"joint_count": 127, "joints": joints},
        "source_body_inventory": [
            {
                "bodyName": "world",
                "parentBodyName": None,
                "jointNames": [],
                "restLocalPositionM": [0.0, 0.0, 0.0],
                "restLocalQuaternion": [0.0, 0.0, 0.0, 1.0],
                "disposition": "pending_manual_review",
                "review_reason": "root",
            },
            {
                "bodyName": "torso",
                "parentBodyName": "world",
                "jointNames": ["torso_joint"],
                "restLocalPositionM": [0.0, 0.0, 0.0],
                "restLocalQuaternion": [0.0, 0.0, 0.0, 1.0],
                "disposition": "pending_manual_review",
                "review_reason": "manual review required",
            },
        ],
        "mappings": [],
        "provenance": {
            "mujoco_trajectory_sha256": "c" * 64,
            "mhr_rest_rig_sha256": "d" * 64,
            "mhr_export_report_sha256": "e" * 64,
        },
        "explicitly_unmapped_bodies": [
            {"sourceBodyName": "torso", "reason": "not mapped in schema fixture"}
        ],
    }


def encoded(document):
    return json.dumps(document, separators=(",", ":"))


def test_accepts_complete_127_joint_pending_review_document():
    document = validate_mhr_mapping_review_document(encoded(valid_document()))
    assert document["target_rig"]["joint_count"] == 127
    assert document["mappings"] == []


@pytest.mark.parametrize("mutate", [
    lambda d: d.update(schema_version=2),
    lambda d: d["target_rig"].update(joint_count=126),
    lambda d: d["target_rig"]["joints"].pop(),
    lambda d: d["target_rig"]["joints"][1].update(parent_index=1),
    lambda d: d["target_rig"]["joints"][1].update(name="joint-0"),
    lambda d: d["source_body_inventory"][1].update(parentBodyName="missing"),
    lambda d: d["source_body_inventory"][1].update(restLocalQuaternion=[0, 0, 0, 2]),
    lambda d: d["source_body_inventory"][1].update(disposition="approved"),
    lambda d: d.update(explicitly_unmapped_bodies=[]),
])
def test_rejects_invalid_schema_hierarchy_or_unresolved_source(mutate):
    document = valid_document()
    mutate(document)
    with pytest.raises(MhrMappingDocumentValidationError):
        validate_mhr_mapping_review_document(encoded(document))


def test_rejects_nan_and_infinity():
    raw = encoded(valid_document()).replace('"position":[0.0,0.0,0.0]', '"position":[NaN,0.0,0.0]', 1)
    with pytest.raises(MhrMappingDocumentValidationError):
        validate_mhr_mapping_review_document(raw)


def test_rejects_non_json_top_level_array():
    with pytest.raises(MhrMappingDocumentValidationError):
        validate_mhr_mapping_review_document("[]")


def test_rejects_duplicate_source_joint_names():
    document = valid_document()
    document["source_body_inventory"][1]["jointNames"] = ["same", "same"]
    with pytest.raises(MhrMappingDocumentValidationError):
        validate_mhr_mapping_review_document(encoded(document))


def test_requires_valid_source_asset_provenance_hashes():
    document = valid_document()
    del document["provenance"]["mhr_rest_rig_sha256"]
    with pytest.raises(MhrMappingDocumentValidationError):
        validate_mhr_mapping_review_document(encoded(document))

    document = valid_document()
    document["provenance"]["mhr_export_report_sha256"] = "not-a-digest"
    with pytest.raises(MhrMappingDocumentValidationError):
        validate_mhr_mapping_review_document(encoded(document))
