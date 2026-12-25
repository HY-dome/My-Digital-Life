from __future__ import annotations

import base64
import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path

import numpy as np
import torch
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.schemas import DeformRequest
from app.skeleton import serialize_skeleton_state

MODEL_DIR = Path(os.environ.get("MHR_MODEL_DIR", "/models"))
DEVICE = torch.device("cpu")
MODEL_VERSION = "1.2.2"
_inference_lock = threading.Lock()
_model = None
_model_error: str | None = None


@asynccontextmanager
async def lifespan(_: FastAPI):
    global _model, _model_error
    if MODEL_DIR.is_dir() and any(MODEL_DIR.iterdir()):
        try:
            from mhr import MHR

            _model = MHR.from_files(device=DEVICE, lod=1, folder=str(MODEL_DIR))
            _model_error = None
        except Exception as exc:  # surfaced through health, never silently masked
            _model = None
            _model_error = f"{type(exc).__name__}: {exc}"
    else:
        _model_error = "MHR assets are not mounted; place the reviewed LOD 1 assets in MHR_MODEL_DIR."
    yield
    _model = None


app = FastAPI(title="My Digital Life MHR Runtime", version="0.1.0", lifespan=lifespan)

_allowed_origins = [origin.strip() for origin in os.environ.get(
    "MHR_CORS_ORIGINS",
    "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8080,http://127.0.0.1:8080",
).split(",") if origin.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Accept"],
)


@app.get("/health")
def health() -> dict:
    return {
        "status": "ready" if _model is not None else "unavailable",
        "service": "my-digital-life-mhr-runtime",
        "runtime_version": "0.1.0",
        "mhr_package_version": MODEL_VERSION,
        "device": str(DEVICE),
        "lod": 1,
        "assets_mounted": MODEL_DIR.is_dir() and any(MODEL_DIR.iterdir()),
        "model_loaded": _model is not None,
        "detail": _model_error,
    }


@app.get("/api/v1/metadata")
def metadata() -> dict:
    return {
        "model": "Meta Momentum Human Rig",
        "package_version": MODEL_VERSION,
        "device": str(DEVICE),
        "lod": 1,
        "identity_coefficient_count": 45,
        "pose_parameter_count": 204,
        "face_expression_coefficient_count": 72,
        "coordinate_units": "meters",
        "geometry_encoding": "base64-float32-little-endian",
        "geometry_components": 3,
        "model_loaded": _model is not None,
        "semantic_parameter_names": None,
        "note": "Parameter names and ranges are not fabricated; this endpoint exposes only verified vector dimensions.",
    }


@app.post("/api/v1/deform")
def deform(request: DeformRequest) -> dict:
    if _model is None:
        raise HTTPException(status_code=503, detail="MHR model is not loaded; check /health and mount reviewed assets.")

    identity = torch.tensor([request.identity_coeffs], dtype=torch.float32, device=DEVICE)
    pose = torch.tensor([request.model_parameters], dtype=torch.float32, device=DEVICE)
    expression = torch.tensor([request.face_expr_coeffs], dtype=torch.float32, device=DEVICE)

    try:
        with _inference_lock, torch.inference_mode():
            vertices, skeleton_state = _model(identity, pose, expression)
            skeleton = _model.character_torch.skeleton
            joint_names = list(skeleton.joint_names)
            joint_parents = skeleton.joint_parents.detach().cpu().numpy()
        vertices_np = vertices.detach().cpu().numpy()
        if vertices_np.ndim != 3 or vertices_np.shape[0] != 1 or vertices_np.shape[2] != 3:
            raise ValueError(f"Unexpected MHR vertex tensor shape: {vertices_np.shape}")
        if not np.isfinite(vertices_np).all():
            raise ValueError("MHR returned non-finite vertex coordinates")

        # MHR's runtime geometry is centimeter-based; the browser contract is meters.
        vertices_m = np.asarray(vertices_np[0] / 100.0, dtype="<f4", order="C")
        return {
            "coordinate_units": "meters",
            "vertex_count": int(vertices_m.shape[0]),
            "components_per_vertex": 3,
            "encoding": "base64-float32-little-endian",
            "vertices": base64.b64encode(vertices_m.tobytes()).decode("ascii"),
            "skeleton": serialize_skeleton_state(
                skeleton_state.detach().cpu().numpy(), joint_names, joint_parents
            ),
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"MHR inference failed: {type(exc).__name__}: {exc}") from exc
