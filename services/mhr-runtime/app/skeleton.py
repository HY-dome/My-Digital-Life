from __future__ import annotations

import math
from typing import Any

import numpy as np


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
    if len(joint_names) != joint_count or parents.shape != (joint_count,):
        raise ValueError("MHR joint names and parent indices must match skeleton state")
    if not np.isfinite(state).all():
        raise ValueError("MHR skeleton state contains non-finite values")
    if not np.issubdtype(parents.dtype, np.integer):
        raise ValueError("MHR joint parent indices must be integers")

    joints = []
    for index, row in enumerate(state[0]):
        quaternion = row[3:7]
        quaternion_norm = float(np.linalg.norm(quaternion))
        if not math.isfinite(quaternion_norm) or quaternion_norm < 1e-8:
            raise ValueError(f"MHR joint {index} has an invalid rotation quaternion")
        joints.append({
            "index": index,
            "name": str(joint_names[index]),
            "parent_index": int(parents[index]),
            "global_position_m": (row[:3] / 100.0).tolist(),
            "global_rotation_xyzw": (quaternion / quaternion_norm).tolist(),
            "global_scale": float(row[7]),
        })

    return {
        "space": "global",
        "coordinate_units": "meters",
        "quaternion_order": "xyzw",
        "scale_semantics": "uniform_multiplicative",
        "joint_count": joint_count,
        "joints": joints,
    }
