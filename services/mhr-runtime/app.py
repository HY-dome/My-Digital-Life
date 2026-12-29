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
from asset_validation import require_mhr_runtime_assets
from schemas import DeformRequest, PoseSensitivityRequest

def _extract_pose_parameter_bounds(
    character: object,
) -> tuple[list[tuple[float, float] | None], list[str | None]]:
    """Read only the explicit min/max records supplied by the MHR asset."""
    transform = getattr(character, "parameter_transform", None)
    names = list(getattr(transform, "parameter_names", []))
    if len(names) < 204 or len(set(names[:204])) != 204:
        raise RuntimeError("MHR assets must expose 204 unique pose parameter names")

    # Do not invent limits for parameters absent from the asset's min/max table.
    bounds: list[tuple[float, float] | None] = [None] * 204
    sources: list[str | None] = [None] * 204
    limits = getattr(character, "parameter_limits", None)
    if limits is None:
        return bounds, sources
    try:
        raw_indices = np.asarray(limits.minmax_parameter_index.detach().cpu().numpy())
        minimum = np.asarray(limits.minmax_min.detach().cpu().numpy(), dtype=np.float64)
        maximum = np.asarray(limits.minmax_max.detach().cpu().numpy(), dtype=np.float64)
    except (AttributeError, TypeError, ValueError) as exc:
        raise RuntimeError("MHR parameter limit metadata is incomplete") from exc
    if (raw_indices.ndim != 1 or not np.issubdtype(raw_indices.dtype, np.integer) or
            minimum.shape != raw_indices.shape or maximum.shape != raw_indices.shape):
        raise RuntimeError("MHR parameter limit arrays have inconsistent dimensions or index types")
    if np.any(raw_indices < 0) or np.any(raw_indices >= len(names)):
        raise RuntimeError("MHR parameter limits reference an invalid model parameter")
    if not np.isfinite(minimum).all() or not np.isfinite(maximum).all():
        raise RuntimeError("MHR pose parameter limits must be finite")
    if np.any(minimum > maximum):
        raise RuntimeError("MHR pose parameter limits are invalid")

    # Match the upstream viewer's indexed assignment semantics for repeated
    # parameter indices: the last declared min/max pair takes precedence.
    for index, lower, upper in zip(raw_indices.astype(np.int64, copy=False), minimum, maximum):
        if index >= 204:
            continue
        bounds[int(index)] = (float(lower), float(upper))
        sources[int(index)] = "asset"
    return bounds, sources


class MHRInference:
    def __init__(self, model: object, max_vertex_count: int = 1_000_000) -> None:
        self.model, self.lock, self.max_vertex_count = model, threading.RLock(), max_vertex_count
        character = getattr(model, "character_torch", None)
        skeleton = getattr(character, "skeleton", None)
        if skeleton is None:
            raise RuntimeError("MHR model does not expose skeleton metadata")
        (self.pose_parameter_bounds, self.pose_parameter_limit_sources) = _extract_pose_parameter_bounds(character)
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
        require_mhr_runtime_assets(model_dir)
        from mhr import MHR
        model = MHR.from_files(folder=model_dir, device="cpu", lod=1, wants_pose_correctives=True)
        model.eval()
        return cls(model, max_vertex_count)

    def pose_sensitivity(self, request: PoseSensitivityRequest) -> dict[str, object]:
        """Compare one bounded pose-parameter perturbation against a baseline inference."""
        self._validate_deform_request(request.baseline)
        parameter_bounds = self.pose_parameter_bounds[request.parameter_index]
        if parameter_bounds is None:
            raise ValueError("Pose sensitivity experiments require an asset-declared parameter range")
        parameter = runtime_metadata(self)["pose_parameters"][request.parameter_index]
        lower, upper = parameter_bounds
        baseline_value = float(request.baseline.model_parameters[request.parameter_index])
        perturbed_value = baseline_value + float(request.delta)
        if perturbed_value < lower or perturbed_value > upper:
            raise ValueError("Perturbed pose parameter would exceed the asset-declared limits")
        if abs(float(request.delta)) < 1e-8:
            raise ValueError("Pose sensitivity delta must be non-zero and have magnitude at least 1e-8 for numerical stability")

        identity = torch.tensor([request.baseline.identity_coeffs], dtype=torch.float32)
        expression = torch.tensor([request.baseline.face_expr_coeffs], dtype=torch.float32)
        baseline_pose_values = list(request.baseline.model_parameters)
        perturbed_pose_values = list(baseline_pose_values)
        perturbed_pose_values[request.parameter_index] = perturbed_value
        baseline_pose = torch.tensor([baseline_pose_values], dtype=torch.float32)
        perturbed_pose = torch.tensor([perturbed_pose_values], dtype=torch.float32)

        with self.lock, torch.inference_mode():
            baseline_vertices, baseline_skeleton = self.model(
                identity_coeffs=identity, model_parameters=baseline_pose,
                face_expr_coeffs=expression, apply_correctives=True,
            )
            perturbed_vertices, perturbed_skeleton = self.model(
                identity_coeffs=identity, model_parameters=perturbed_pose,
                face_expr_coeffs=expression, apply_correctives=True,
            )

        base_vertices = baseline_vertices[0].detach().cpu().numpy().astype(np.float64)
        changed_vertices = perturbed_vertices[0].detach().cpu().numpy().astype(np.float64)
        base_skeleton = baseline_skeleton[0].detach().cpu().numpy().astype(np.float64)
        changed_skeleton = perturbed_skeleton[0].detach().cpu().numpy().astype(np.float64)
        if (base_vertices.ndim != 2 or base_vertices.shape[1] != 3 or
                base_vertices.shape != changed_vertices.shape or len(base_vertices) != self.vertex_count or
                len(base_vertices) > self.max_vertex_count or base_skeleton.shape != (127, 8) or
                changed_skeleton.shape != (127, 8) or not np.isfinite(base_vertices).all() or
                not np.isfinite(changed_vertices).all() or not np.isfinite(base_skeleton).all() or
                not np.isfinite(changed_skeleton).all()):
            raise RuntimeError("MHR returned invalid data during pose sensitivity comparison")
        if np.any(base_skeleton[:, 7] <= 0) or np.any(changed_skeleton[:, 7] <= 0):
            raise RuntimeError("MHR returned invalid joint scale during pose sensitivity comparison")

        displacement_m = np.linalg.norm(changed_vertices - base_vertices, axis=1) / 100.0
        joint_deltas = []
        for index, (before, after) in enumerate(zip(base_skeleton, changed_skeleton)):
            translation_delta_m = (after[:3] - before[:3]) / 100.0
            q_before = before[3:7]
            q_after = after[3:7]
            norm_before = float(np.linalg.norm(q_before))
            norm_after = float(np.linalg.norm(q_after))
            if norm_before < 1e-8 or norm_after < 1e-8:
                raise RuntimeError(f"MHR returned invalid quaternion during sensitivity comparison at joint {index}")
            q_before = q_before / norm_before
            q_after = q_after / norm_after
            dot = float(np.clip(abs(np.dot(q_before, q_after)), 0.0, 1.0))
            rotation_delta_degrees = float(np.degrees(2.0 * np.arccos(dot)))
            scale_delta = float(after[7] - before[7])
            if (np.any(translation_delta_m != 0) or rotation_delta_degrees > 1e-7 or
                    abs(scale_delta) > 1e-8):
                joint_deltas.append({
                    "joint_index": index,
                    "joint_name": self.joint_names[index],
                    "translation_delta_m": [float(value) for value in translation_delta_m],
                    "translation_delta_m_per_parameter_unit": [float(value / request.delta) for value in translation_delta_m],
                    "rotation_delta_degrees": rotation_delta_degrees,
                    "rotation_delta_degrees_per_parameter_unit": rotation_delta_degrees / abs(float(request.delta)),
                    "scale_delta": scale_delta,
                    "scale_delta_per_parameter_unit": scale_delta / float(request.delta),
                })

        return {
            "model_family": "MHR v1.2.2",
            "experiment": "single_parameter_finite_difference",
            "verification": "model_response_only_not_anatomical_validation",
            "parameter": {
                "index": request.parameter_index,
                "name": parameter["name"],
                "baseline_value": baseline_value,
                "perturbed_value": perturbed_value,
                "delta": float(request.delta),
                "asset_min": parameter["min"] if self.pose_parameter_limit_sources[request.parameter_index] == "asset" else None,
                "asset_max": parameter["max"] if self.pose_parameter_limit_sources[request.parameter_index] == "asset" else None,
                "supported_min": lower,
                "supported_max": upper,
                "limit_source": self.pose_parameter_limit_sources[request.parameter_index],
                "affected_joint_metadata": parameter["joints"],
                "linear_transform_channels": parameter["joint_influences"],
            },
            "response": {
                "changed_joint_count": len(joint_deltas),
                "joint_deltas": joint_deltas,
                "vertex_count": int(len(displacement_m)),
                "vertex_displacement_rms_m": float(np.sqrt(np.mean(np.square(displacement_m)))),
                "vertex_displacement_rms_m_per_parameter_unit": float(np.sqrt(np.mean(np.square(displacement_m))) / abs(float(request.delta))),
                "vertex_displacement_max_m": float(np.max(displacement_m)),
                "vertex_displacement_max_m_per_parameter_unit": float(np.max(displacement_m) / abs(float(request.delta))),
            },
            "limitations": [
                "This is a finite-difference comparison of two MHR model outputs, not a human biomechanics measurement.",
                "A parameter may affect multiple coupled joints and mesh regions.",
                "Quaternion differences are reported as shortest-arc angular distance, not anatomical joint angles.",
                "The result does not establish semantic action correctness, balance, contact, muscle force, or injury safety."
            ],
        }

    def _validate_deform_request(self, request: DeformRequest) -> None:
        for field_name, values, lower, upper in (
            ("identity_coeffs", request.identity_coeffs, -3.0, 3.0),
            ("face_expr_coeffs", request.face_expr_coeffs, -1.0, 1.0),
        ):
            for index, value in enumerate(values):
                if not np.isfinite(value) or value < lower or value > upper:
                    raise ValueError(
                        f"{field_name}[{index}] is outside the supported range [{lower}, {upper}]"
                    )
        float32_max = float(np.finfo(np.float32).max)
        for index, value in enumerate(request.model_parameters):
            if not np.isfinite(value) or abs(value) > float32_max:
                raise ValueError(
                    f"model_parameters[{index}] cannot be represented as a finite float32 value"
                )
            bounds = self.pose_parameter_bounds[index]
            if bounds is not None and not bounds[0] <= value <= bounds[1]:
                raise ValueError(
                    f"model_parameters[{index}] is outside the asset-declared limits "
                    f"[{bounds[0]}, {bounds[1]}]"
                )

    def deform(self, request: DeformRequest) -> dict[str, object]:
        self._validate_deform_request(request)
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
        "rig_skeleton_available": False,
        "rig_joint_count": 0,
        "rig_joints": [],
    }
    if engine is None:
        return result

    # Publish the exact asset-derived rig hierarchy. Joint names are upstream
    # rig identifiers; this metadata deliberately does not label them as
    # medically validated anatomical structures.
    child_indices: list[list[int]] = [[] for _ in engine.joint_names]
    root_index = -1
    for joint_index, parent_index in enumerate(engine.joint_parents):
        if parent_index == -1:
            root_index = joint_index
        else:
            child_indices[parent_index].append(joint_index)

    depth_by_index = [-1] * len(engine.joint_names)
    depth_by_index[root_index] = 0
    queue = [root_index]
    cursor = 0
    while cursor < len(queue):
        parent_index = queue[cursor]
        cursor += 1
        for child_index in child_indices[parent_index]:
            depth_by_index[child_index] = depth_by_index[parent_index] + 1
            queue.append(child_index)
    if len(queue) != len(engine.joint_names) or any(depth < 0 for depth in depth_by_index):
        raise RuntimeError("MHR rig hierarchy is not fully connected to its root")

    # Derive subtree sizes in reverse breadth-first order. This describes rig
    # topology only; it does not infer anatomical regions or bone identities.
    subtree_joint_count = [1] * len(engine.joint_names)
    for joint_index in reversed(queue):
        parent_index = engine.joint_parents[joint_index]
        if parent_index >= 0:
            subtree_joint_count[parent_index] += subtree_joint_count[joint_index]

    result["rig_skeleton_available"] = True
    result["rig_joint_count"] = len(engine.joint_names)
    result["rig_joints"] = [
        {
            "index": index,
            "name": name,
            "parent_index": engine.joint_parents[index],
            "parent_name": (
                engine.joint_names[engine.joint_parents[index]]
                if engine.joint_parents[index] >= 0 else None
            ),
            "child_indices": child_indices[index],
            "child_count": len(child_indices[index]),
            "is_leaf": not child_indices[index],
            "depth": depth_by_index[index],
            "subtree_joint_count": subtree_joint_count[index],
        }
        for index, name in enumerate(engine.joint_names)
    ]

    character = engine.model.character_torch
    parameter_transform = character.parameter_transform
    all_names = list(parameter_transform.parameter_names)
    pose_names = all_names[:204]
    if len(pose_names) != 204 or len(set(pose_names)) != 204:
        raise RuntimeError("MHR assets must expose 204 unique pose parameter names")

    pose_limits = np.full((204, 2), np.nan, dtype=np.float32)
    for index, bounds in enumerate(engine.pose_parameter_bounds):
        if bounds is not None:
            pose_limits[index] = bounds
    bounded = np.isfinite(pose_limits).all(axis=1)
    if np.any(pose_limits[bounded, 0] > pose_limits[bounded, 1]):
        raise RuntimeError("MHR pose parameter limits are invalid")

    matrix = parameter_transform.parameter_transform.detach().cpu().numpy()
    if matrix.ndim != 2 or matrix.shape[1] != len(all_names) or matrix.shape[0] != 127 * 7:
        raise RuntimeError("MHR parameter transform dimensions do not match the asset parameter names and 127-joint rig")
    if not np.isfinite(matrix).all():
        raise RuntimeError("MHR parameter transform must contain only finite coefficients")

    # The upstream rig parameter transform emits seven local channels:
    # translation XYZ, Euler rotation XYZ, and base-2 logarithmic uniform scale.
    # The evaluated global skeleton state is a different eight-value layout:
    # translation XYZ, quaternion XYZW, and multiplicative scale.
    # These coefficients are transform-channel influences, not joint angles.
    joint_channels = (
        "translation_x", "translation_y", "translation_z",
        "rotation_euler_x", "rotation_euler_y", "rotation_euler_z", "log2_scale"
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
            "limit_source": engine.pose_parameter_limit_sources[index] or "unbounded",
            "value": 0.0,
            "joints": joints,
            "joint_influences": joint_influences,
        })
    result["pose_metadata_available"] = True
    result["pose_parameters"] = pose_parameters
    return result


def _runtime_load_diagnostic(error: Exception, model_dir: Path) -> dict[str, str]:
    """Return actionable startup diagnostics without exposing the asset path."""
    if isinstance(error, FileNotFoundError):
        code = "missing_or_empty_assets"
    elif isinstance(error, ModuleNotFoundError):
        code = "missing_runtime_dependency"
    elif isinstance(error, RuntimeError):
        code = "invalid_model_assets_or_runtime"
    else:
        code = "model_load_failed"
    message = str(error).replace(str(model_dir), "$MHR_MODEL_DIR")
    try:
        message = message.replace(str(model_dir.resolve()), "$MHR_MODEL_DIR")
    except OSError:
        pass
    return {"code": code, "message": message[:500] or type(error).__name__}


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
            state["load_error"] = exc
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
            error = state["load_error"]
            response: dict[str, object] = {
                "status": "loading" if error is None else "unavailable",
                "service": "mhr-runtime",
                "ready": False,
            }
            if isinstance(error, Exception):
                response["error"] = _runtime_load_diagnostic(error, model_dir)
            return response
        return {"status": "ready", "service": "mhr-runtime", "ready": True,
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
    @application.post("/api/v1/pose-sensitivity")
    def pose_sensitivity(request: PoseSensitivityRequest):
        engine = state["engine"]
        if engine is None:
            raise HTTPException(status_code=503, detail="MHR model is not ready")
        try:
            return engine.pose_sensitivity(request)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=422, detail="MHR sensitivity experiment could not produce valid model output") from exc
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
