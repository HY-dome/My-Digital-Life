from __future__ import annotations

import math
from typing import Any

import numpy as np


def _validate_parent_hierarchy(parents: np.ndarray, joint_count: int) -> None:
    if parents.shape != (joint_count,):
        raise ValueError("MHR joint parent indices must match the joint count")
    if not np.issubdtype(parents.dtype, np.integer):
        raise ValueError("MHR joint parent indices must be integers")
    if np.count_nonzero(parents == -1) != 1:
        raise ValueError("MHR skeleton must have exactly one root")
    for index, parent in enumerate(parents):
        parent_index = int(parent)
        if parent_index < -1 or parent_index >= joint_count or parent_index == index:
            raise ValueError(f"MHR joint {index} has an invalid parent index")

    state = np.zeros(joint_count, dtype=np.uint8)

    def visit(index: int) -> None:
        if state[index] == 1:
            raise ValueError("MHR skeleton hierarchy contains a cycle")
        if state[index] == 2:
            return
        state[index] = 1
        parent = int(parents[index])
        if parent != -1:
            visit(parent)
        state[index] = 2

    for index in range(joint_count):
        visit(index)


def serialize_skeleton_state(
    skeleton_state: np.ndarray,
    joint_names: list[str],
    joint_parents: np.ndarray,
) -> dict[str, Any]:
    """Serialize MHR global joint states: XYZ cm, quaternion XYZW, uniform scale."""
    state = np.asarray(skeleton_state, dtype=np.float64)
    parents = np.asarray(joint_parents)

    if state.ndim != 3 or state.shape[0] != 1 or state.shape[2] != 8:
        raise ValueError(f"Expected MHR skeleton state shape (1, joints, 8), got {state.shape}")
    joint_count = state.shape[1]
    if len(joint_names) != joint_count:
        raise ValueError("MHR joint names must match the skeleton state")
    if not np.isfinite(state).all():
        raise ValueError("MHR skeleton state contains non-finite values")
    _validate_parent_hierarchy(parents, joint_count)

    joints = []
    for index, row in enumerate(state[0]):
        quaternion = row[3:7]
        quaternion_norm = float(np.linalg.norm(quaternion))
        scale = float(row[7])
        if not math.isfinite(quaternion_norm) or quaternion_norm < 1e-8:
            raise ValueError(f"MHR joint {index} has an invalid rotation quaternion")
        if not math.isfinite(scale) or scale <= 0:
            raise ValueError(f"MHR joint {index} has an invalid uniform scale")
        joints.append({
            "index": index,
            "name": str(joint_names[index]),
            "parent_index": int(parents[index]),
            "global_position_m": (row[:3] / 100.0).tolist(),
            "global_rotation_xyzw": (quaternion / quaternion_norm).tolist(),
            "global_scale": scale,
        })

    return {
        "space": "global",
        "coordinate_units": "meters",
        "quaternion_order": "xyzw",
        "scale_semantics": "uniform_multiplicative",
        "joint_count": joint_count,
        "joints": joints,
    }
