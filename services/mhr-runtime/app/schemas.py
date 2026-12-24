from __future__ import annotations

import math
from typing import Annotated

from pydantic import BaseModel, Field, field_validator


class DeformRequest(BaseModel):
    identity_coeffs: Annotated[list[float], Field(min_length=45, max_length=45)]
    model_parameters: Annotated[list[float], Field(min_length=204, max_length=204)]
    face_expr_coeffs: Annotated[list[float], Field(min_length=72, max_length=72)]

    @field_validator("identity_coeffs", "model_parameters", "face_expr_coeffs")
    @classmethod
    def values_must_be_finite(cls, values: list[float]) -> list[float]:
        if not all(math.isfinite(value) for value in values):
            raise ValueError("All model coefficients must be finite numbers")
        return values
