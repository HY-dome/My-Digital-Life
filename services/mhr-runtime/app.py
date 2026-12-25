"""CPU-first FastAPI adapter for Meta's PyTorch-only MHR model."""
from __future__ import annotations
import base64, os, threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable
import numpy as np
import torch
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from schemas import DeformRequest

class MHRInference:
    def __init__(self, model: object, max_vertex_count: int = 1_000_000) -> None:
        self.model, self.lock, self.max_vertex_count = model, threading.RLock(), max_vertex_count
        character = getattr(model, "character_torch", None)
        skeleton = getattr(character, "skeleton", None)
        if skeleton is None:
            raise RuntimeError("MHR model does not expose skeleton metadata")
        self.joint_names = [str(name) for name in skeleton.joint_names]
        self.joint_parents = [int(parent) for parent in skeleton.joint_parents]
        if len(self.joint_names) != 127 or len(self.joint_parents) != 127:
            raise RuntimeError(f"Expected 127 MHR joints, got {len(self.joint_names)}")
        if len(set(self.joint_names)) != len(self.joint_names):
            raise RuntimeError("MHR joint names must be unique")
        if sum(parent < 0 for parent in self.joint_parents) != 1:
            raise RuntimeError("MHR skeleton must have exactly one root")
        for index, parent in enumerate(self.joint_parents):
            if parent >= 127 or parent == index or parent < -1:
                raise RuntimeError(f"Invalid MHR parent index at joint {index}")
        # Every parent chain must terminate at the single root; reject cycles
        # before any global-to-local transform conversion is attempted.
        visit_state = [0] * 127
        def visit(index: int) -> None:
            if visit_state[index] == 1:
                raise RuntimeError("MHR skeleton hierarchy contains a cycle")
            if visit_state[index] == 2:
                return
            visit_state[index] = 1
            parent = self.joint_parents[index]
            if parent != -1:
                visit(parent)
            visit_state[index] = 2
        for index in range(127):
            visit(index)
        self.vertex_count = int(model.character_torch.mesh.rest_vertices.shape[0])
        if not 1 <= self.vertex_count <= max_vertex_count:
            raise RuntimeError("MHR model vertex count exceeds configured limit")
        raw_faces = model.character_torch.mesh.faces
        if hasattr(raw_faces, "detach"):
            raw_faces = raw_faces.detach().cpu().numpy()
        faces = np.asarray(raw_faces)
        if faces.ndim != 2 or faces.shape[1] != 3 or faces.shape[0] < 1:
            raise RuntimeError("MHR model must expose a non-empty triangular topology")
        if not np.issubdtype(faces.dtype, np.integer):
            raise RuntimeError("MHR triangle indices must be integers")
        if int(faces.min()) < 0 or int(faces.max()) >= self.vertex_count:
            raise RuntimeError("MHR triangle topology references an invalid vertex")
        self.faces = np.ascontiguousarray(faces, dtype="<u4")

    def topology(self) -> dict[str, object]:
        """Return the exact triangle index order for the model's native LOD."""
        return {
            "vertex_count": self.vertex_count,
            "triangle_count": int(self.faces.shape[0]),
            "index_count": int(self.faces.size),
            "encoding": "base64-uint32-little-endian",
            "indices": base64.b64encode(self.faces.tobytes()).decode("ascii"),
        }

    @classmethod
    def from_assets(cls, model_dir: Path, max_vertex_count: int) -> "MHRInference":
        if not (model_dir / "rig.npz").is_file() or not (model_dir / "lod1.npz").is_file():
            raise FileNotFoundError(f"Expected rig.npz and lod1.npz in {model_dir}; run mhr-download-assets --lod 1")
        from mhr import MHR
        model = MHR.from_files(folder=model_dir, device="cpu", lod=1, wants_pose_correctives=True)
        model.eval()
        return cls(model, max_vertex_count)

    def deform(self, request: DeformRequest) -> dict[str, object]:
        identity = torch.tensor([request.identity_coeffs], dtype=torch.float32)
        pose = torch.tensor([request.model_parameters], dtype=torch.float32)
        expression = torch.tensor([request.face_expr_coeffs], dtype=torch.float32)
        with self.lock, torch.inference_mode():
            vertices, skeleton_state = self.model(
                identity_coeffs=identity, model_parameters=pose,
                face_expr_coeffs=expression, apply_correctives=True,
            )
        vertices_np = vertices[0].detach().cpu().numpy()
        skeleton_np = skeleton_state[0].detach().cpu().numpy()
        if vertices_np.ndim != 2 or vertices_np.shape[1] != 3 or len(vertices_np) != self.vertex_count:
            raise RuntimeError("MHR returned an unexpected vertex shape")
        if len(vertices_np) > self.max_vertex_count or skeleton_np.shape != (127, 8):
            raise RuntimeError("MHR returned an unexpected rig shape")
        if not np.isfinite(vertices_np).all() or not np.isfinite(skeleton_np).all():
            raise RuntimeError("MHR produced non-finite geometry or skeleton values")
        # MHR state is translation XYZ, quaternion XYZW, uniform scale.
        # Official MHR geometry coordinates are centimeters; web contract is meters.
        vertices_m = np.ascontiguousarray(vertices_np / 100.0, dtype="<f4")
        joints = []
        for index, state in enumerate(skeleton_np):
            quaternion = state[3:7].astype(np.float64)
            norm = float(np.linalg.norm(quaternion))
            scale = float(state[7])
            if not np.isfinite(norm) or norm < 1e-8 or not np.isfinite(scale) or scale <= 0:
                raise RuntimeError(f"MHR returned invalid transform at joint {index}")
            quaternion /= norm
            joints.append({
                "index": index, "name": self.joint_names[index],
                "parent_index": self.joint_parents[index],
                "global_position_m": [float(value) / 100.0 for value in state[:3]],
                "global_rotation_xyzw": [float(value) for value in quaternion],
                "global_scale": scale,
            })
        return {
            "coordinate_units": "meters", "vertex_count": len(vertices_m),
            "components_per_vertex": 3, "encoding": "base64-float32-little-endian",
            "vertices": base64.b64encode(vertices_m.tobytes()).decode("ascii"),
            "skeleton": {
                "space": "global", "coordinate_units": "meters",
                "quaternion_order": "xyzw", "scale_semantics": "uniform_multiplicative",
                "joint_count": len(joints), "joints": joints,
            },
        }

def runtime_metadata() -> dict[str, object]:
    """Expose the official MHR v1.x semantic expression names and dimensions."""
    from mhr import FACE_EXPRESSION_NAMES
    names = list(FACE_EXPRESSION_NAMES)
    if len(names) != 72 or len(set(names)) != 72:
        raise RuntimeError("MHR package must expose 72 unique facial expression names")
    return {
        "model_family": "MHR v1.x",
        "identity_coefficient_count": 45,
        "model_parameter_count": 204,
        "face_expression_count": len(names),
        "face_expression_names": names,
        "face_expression_range": {"min": -1.0, "max": 1.0},
    }


def create_app(model_loader: Callable[[Path, int], MHRInference] | None = None) -> FastAPI:
    model_dir = Path(os.getenv("MHR_MODEL_DIR", "/models/assets"))
    max_vertices = int(os.getenv("MHR_MAX_VERTEX_COUNT", "1000000"))
    if max_vertices < 1:
        raise ValueError("MHR_MAX_VERTEX_COUNT must be positive")
    loader = model_loader or MHRInference.from_assets
    state: dict[str, object] = {"engine": None, "load_error": None}
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            state["engine"] = loader(model_dir, max_vertices)
        except Exception as exc:
            state["load_error"] = str(exc)
        yield
        state["engine"] = None
    application = FastAPI(title="My Digital Life MHR Runtime", version="0.1.0", lifespan=lifespan)
    origins = [x.strip() for x in os.getenv(
        "MHR_CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8080,http://127.0.0.1:8080"
    ).split(",") if x.strip()]
    application.add_middleware(CORSMiddleware, allow_origins=origins,
        allow_credentials=False, allow_methods=["GET", "POST"], allow_headers=["Content-Type"])
    @application.get("/health")
    def health():
        engine = state["engine"]
        if engine is None:
            return {"status": "loading" if state["load_error"] is None else "unavailable",
                    "service": "mhr-runtime"}
        return {"status": "ready", "service": "mhr-runtime",
                "joint_count": len(engine.joint_names), "vertex_count": engine.vertex_count,
                "triangle_count": int(engine.faces.shape[0])}
    @application.get("/api/v1/metadata")
    def metadata():
        try:
            return runtime_metadata()
        except (ImportError, RuntimeError) as exc:
            raise HTTPException(status_code=503, detail="MHR expression metadata is unavailable") from exc
    @application.get("/api/v1/topology")
    def topology():
        engine = state["engine"]
        if engine is None:
            raise HTTPException(status_code=503, detail="MHR model is not ready")
        return engine.topology()
    @application.post("/api/v1/deform")
    def deform(request: DeformRequest):
        engine = state["engine"]
        if engine is None:
            raise HTTPException(status_code=503, detail="MHR model is not ready")
        try:
            return engine.deform(request)
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=422, detail="MHR inference rejected the supplied model state") from exc
    return application

app = create_app()
