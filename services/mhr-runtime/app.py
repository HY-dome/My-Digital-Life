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

def _pose_category(name: str) -> str:
    """Mirror the official MHR viewer's name-based anatomical grouping."""
    if name.startswith("root_"):
        return "Root"
    if name.startswith("spine"):
        return "Spine"
    if name.startswith(("neck_", "head_")):
        return "Neck & head"
    if name.startswith(("r_clavicle", "r_uparm", "r_elbow", "r_lowarm", "r_wrist")):
        return "Right arm"
    if name.startswith(("l_clavicle", "l_uparm", "l_elbow", "l_lowarm", "l_wrist")):
        return "Left arm"
    if name.startswith(("r_upleg", "r_knee", "r_lowleg", "r_foot", "r_ball", "r_subtalar", "r_talocrural")):
        return "Right leg"
    if name.startswith(("l_upleg", "l_knee", "l_lowleg", "l_foot", "l_ball", "l_subtalar", "l_talocrural")):
        return "Left leg"
    if name.startswith(("r_thumb", "r_index", "r_middle", "r_ring", "r_pinky")):
        return "Right hand"
    if name.startswith(("l_thumb", "l_index", "l_middle", "l_ring", "l_pinky")):
        return "Left hand"
    if name.startswith("scale_"):
        return "Proportions"
    return "Flexible body"


def runtime_metadata(engine: MHRInference | None = None) -> dict[str, object]:
    """Expose official MHR dimensions and asset-derived pose parameter metadata."""
    from mhr import FACE_EXPRESSION_NAMES
    names = list(FACE_EXPRESSION_NAMES)
    if len(names) != 72 or len(set(names)) != 72:
        raise RuntimeError("MHR package must expose 72 unique facial expression names")

    result: dict[str, object] = {
        "model_family": "MHR v1.2.2",
        "identity_coefficient_count": 45,
        "identity_coefficient_range": {"min": -3.0, "max": 3.0},
        "model_parameter_count": 204,
        "face_expression_count": len(names),
        "face_expression_names": names,
        "face_expression_range": {"min": -1.0, "max": 1.0},
        "pose_metadata_available": False,
        "pose_parameters": [],
    }
    if engine is None:
        return result

    character = engine.model.character_torch
    parameter_transform = character.parameter_transform
    all_names = list(parameter_transform.parameter_names)
    pose_names = all_names[:204]
    if len(pose_names) != 204 or len(set(pose_names)) != 204:
        raise RuntimeError("MHR assets must expose 204 unique pose parameter names")

    limits = character.parameter_limits
    pose_limits = np.full((204, 2), np.nan, dtype=np.float32)
    if bool(getattr(limits, "has_minmax", False)):
        limit_indices = np.asarray(limits.minmax_parameter_index.detach().cpu().numpy(), dtype=np.int64)
        limit_min = np.asarray(limits.minmax_min.detach().cpu().numpy(), dtype=np.float32)
        limit_max = np.asarray(limits.minmax_max.detach().cpu().numpy(), dtype=np.float32)
        if limit_indices.shape != limit_min.shape or limit_indices.shape != limit_max.shape:
            raise RuntimeError("MHR parameter limit arrays have inconsistent dimensions")
        if np.any(limit_indices < 0) or np.any(limit_indices >= len(all_names)):
            raise RuntimeError("MHR parameter limits reference an invalid model parameter")
        if not np.isfinite(limit_min).all() or not np.isfinite(limit_max).all():
            raise RuntimeError("MHR pose parameter limits must be finite")
        pose_limit_mask = limit_indices < 204
        pose_indices = limit_indices[pose_limit_mask]
        pose_limits[pose_indices, 0] = limit_min[pose_limit_mask]
        pose_limits[pose_indices, 1] = limit_max[pose_limit_mask]
    bounded = np.isfinite(pose_limits).all(axis=1)
    if np.any(pose_limits[bounded, 0] > pose_limits[bounded, 1]):
        raise RuntimeError("MHR pose parameter limits are invalid")

    matrix = parameter_transform.parameter_transform.detach().cpu().numpy()
    if matrix.ndim != 2 or matrix.shape[1] != len(all_names) or matrix.shape[0] != 127 * 7:
        raise RuntimeError("MHR parameter transform dimensions do not match the asset parameter names and 127-joint rig")
    if not np.isfinite(matrix).all():
        raise RuntimeError("MHR parameter transform must contain only finite coefficients")

    # MHR's 7-value local joint state is translation XYZ, quaternion XYZW, scale.
    # These are transform-channel influences, not anatomical joint angles.
    joint_channels = (
        "translation_x", "translation_y", "translation_z",
        "rotation_x", "rotation_y", "rotation_z", "rotation_w", "scale"
    )
    # The model state has seven values per joint: translation XYZ, quaternion XYZW,
    # and scale is supplied separately in the runtime state. parameter_transform
    # therefore maps to the seven state channels below.
    joint_channels = (
        "translation_x", "translation_y", "translation_z",
        "rotation_x", "rotation_y", "rotation_z", "rotation_w"
    )
    influence = matrix[:, :204].T.reshape(204, 127, 7)
    pose_parameters = []
    for index, name in enumerate(pose_names):
        parameter_influence = influence[index]
        joints = []
        joint_influences = []
        for joint_index in np.flatnonzero(np.any(parameter_influence != 0, axis=1)):
            channels = []
            for channel_index, channel_name in enumerate(joint_channels):
                coefficients = parameter_influence[joint_index, channel_index]
                if coefficients != 0:
                    channels.append({
                        "channel": channel_name,
                        "coefficient": float(coefficients),
                    })
            joints.append(engine.joint_names[int(joint_index)])
            joint_influences.append({
                "joint": engine.joint_names[int(joint_index)],
                "channels": channels,
            })
        pose_parameters.append({
            "index": index,
            "name": str(name),
            "label": str(name),
            "category": _pose_category(str(name)),
            "min": float(pose_limits[index, 0]) if bounded[index] else None,
            "max": float(pose_limits[index, 1]) if bounded[index] else None,
            "bounded": bool(bounded[index]),
            "value": 0.0,
            "joints": joints,
            "joint_influences": joint_influences,
        })
    result["pose_metadata_available"] = True
    result["pose_parameters"] = pose_parameters
    return result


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
            return runtime_metadata(state["engine"] if isinstance(state["engine"], MHRInference) else None)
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
