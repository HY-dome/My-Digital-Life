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
