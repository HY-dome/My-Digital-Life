"""Validated HTTP contracts for the isolated MHR inference service."""
import math
from pydantic import BaseModel, ConfigDict, Field, field_validator

class DeformRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    identity_coeffs: list[float] = Field(min_length=45, max_length=45)
    model_parameters: list[float] = Field(min_length=204, max_length=204)
    face_expr_coeffs: list[float] = Field(min_length=72, max_length=72)

    @field_validator("identity_coeffs", "model_parameters", "face_expr_coeffs")
    @classmethod
    def finite_values(cls, values: list[float]) -> list[float]:
        if not all(math.isfinite(value) for value in values):
            raise ValueError("All model parameters must be finite numbers")
        return values


class PoseSensitivityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    baseline: DeformRequest
    parameter_index: int = Field(ge=0, le=203)
    delta: float = Field(gt=-1.0, lt=1.0)

    @field_validator("delta")
    @classmethod
    def finite_delta(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Pose sensitivity delta must be finite")
        if abs(value) < 1e-8:
            raise ValueError("Pose sensitivity delta magnitude must be at least 1e-8 for numerical stability")
        return value
