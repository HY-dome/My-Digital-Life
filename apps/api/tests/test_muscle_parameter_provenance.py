"""肌肉参数来源与校准状态的可信边界测试。"""
import pytest

from app.ai.muscle_dynamics import (
    MuscleDynamicsError,
    _normalize_muscle_parameter_provenance,
)


def test_assumed_muscle_parameters_default_to_unverified_sandbox_state():
    result = _normalize_muscle_parameter_provenance()
    assert result == {
        "parameter_source_type": "assumed",
        "parameter_source_name": None,
        "parameter_source_version": None,
        "parameter_source_locator": None,
        "parameter_source_license": None,
        "parameter_source_sha256": None,
        "calibration_status": "not_calibrated",
    }


def test_literature_parameters_require_traceable_source_and_license():
    with pytest.raises(MuscleDynamicsError, match="require source name"):
        _normalize_muscle_parameter_provenance(source_type="literature")
    result = _normalize_muscle_parameter_provenance(
        source_type="literature",
        source_name="Example publication",
        source_version="2024",
        source_locator="doi:10.0000/example",
        source_license="publisher terms",
        source_sha256="A" * 64,
    )
    assert result["parameter_source_type"] == "literature"
    assert result["parameter_source_sha256"] == "a" * 64
    assert result["calibration_status"] == "not_calibrated"


def test_measured_parameters_require_measurement_provenance():
    with pytest.raises(MuscleDynamicsError, match="require source name"):
        _normalize_muscle_parameter_provenance(source_type="measured", source_name="Lab")
    result = _normalize_muscle_parameter_provenance(
        source_type="measured",
        source_name="Lab protocol",
        source_version="protocol-v1",
        source_locator="internal://dataset/record-001",
        source_license="restricted research data",
    )
    assert result["parameter_source_type"] == "measured"
    assert result["parameter_source_locator"] == "internal://dataset/record-001"


@pytest.mark.parametrize("digest", ["", "xyz", "a" * 63, "g" * 64])
def test_rejects_malformed_optional_source_sha256(digest):
    with pytest.raises(MuscleDynamicsError, match="64-character hexadecimal"):
        _normalize_muscle_parameter_provenance(source_sha256=digest)


def test_rejects_untrusted_calibrated_source_class():
    with pytest.raises(MuscleDynamicsError, match="must be assumed"):
        _normalize_muscle_parameter_provenance(source_type="calibrated")


def test_rejects_blank_or_oversized_provenance_fields():
    with pytest.raises(MuscleDynamicsError, match="non-empty string"):
        _normalize_muscle_parameter_provenance(source_name="  ")
    with pytest.raises(MuscleDynamicsError, match="within 240 characters"):
        _normalize_muscle_parameter_provenance(source_name="x" * 241)
