#!/usr/bin/env python3
"""使用 MuJoCo 官方 Python 绑定编译并可选步进 MJCF 模型。"""
from __future__ import annotations
import argparse, json, math, sys
from pathlib import Path
from typing import Any

class MujocoRuntimeValidationError(RuntimeError):
    """MuJoCo 官方运行时加载或执行模型失败。"""

def validate_mujoco_model(model_path: str | Path, steps: int = 0) -> dict[str, Any]:
    path = Path(model_path).resolve()
    if not path.is_file():
        raise MujocoRuntimeValidationError(f"MJCF 主模型文件不存在：{path}")
    if not isinstance(steps, int) or isinstance(steps, bool) or steps < 0:
        raise MujocoRuntimeValidationError("仿真步数必须是大于或等于零的整数")
    try:
        import mujoco
    except ImportError as exc:
        raise MujocoRuntimeValidationError("未安装 MuJoCo Python 绑定。请安装 tools/mujoco-runtime-requirements.txt") from exc
    try:
        model = mujoco.MjModel.from_xml_path(str(path))
        data = mujoco.MjData(model)
        keyframe_index = 0 if model.nkey > 0 else None
        if keyframe_index is not None:
            mujoco.mj_resetDataKeyframe(model, data, keyframe_index)
        else:
            mujoco.mj_resetData(model, data)
        mujoco.mj_forward(model, data)
        for _ in range(steps):
            mujoco.mj_step(model, data)
    except Exception as exc:
        raise MujocoRuntimeValidationError(f"MuJoCo 官方运行时编译或执行 MJCF 失败：{type(exc).__name__}: {exc}") from exc
    arrays = {"qpos": data.qpos, "qvel": data.qvel, "act": data.act, "qacc": data.qacc}
    finite_state = all(math.isfinite(float(value)) for values in arrays.values() for value in values)
    if not finite_state:
        raise MujocoRuntimeValidationError("MuJoCo 初始化或步进后出现非有限状态数值")
    dimensions = {key: int(getattr(model, key)) for key in (
        "nbody", "njnt", "nq", "nv", "nu", "na", "ntendon", "ngeom", "nsite", "nmesh", "neq", "nkey"
    )}
    return {
        "schema_version": 1, "engine": "MuJoCo", "engine_version": str(mujoco.mj_versionString()),
        "model_path": str(path), "compiled": True, "forward_dynamics_initialized": True,
        "initialization_source": "keyframe" if keyframe_index is not None else "model_default",
        "keyframe_index": keyframe_index,
        "simulation_steps": steps, "simulation_time_seconds": float(data.time),
        "state_is_finite": finite_state, "dimensions": dimensions, "runtime_validation": "passed",
        "limitations": [
            "该报告证明指定 MJCF 在当前 MuJoCo 版本中可编译并完成指定步数的数值步进。",
            "它不证明模型参数经过人体校准、动作符合生理规律或能映射到 MHR 127 关节。",
            "该工具不进行渲染，也不验证网格视觉质量或第三方资产的再分发许可。"
        ]
    }

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="使用 MuJoCo 官方运行时验证 MJCF 模型")
    parser.add_argument("model", help="MJCF 主 XML 文件路径")
    parser.add_argument("--steps", type=int, default=0, help="初始化后执行的仿真步数，默认 0")
    parser.add_argument("--output", help="可选 JSON 报告输出路径")
    args = parser.parse_args(argv)
    try:
        report = validate_mujoco_model(args.model, args.steps)
    except (MujocoRuntimeValidationError, OSError) as exc:
        print(f"MuJoCo 运行时验证失败：{exc}", file=sys.stderr)
        return 2
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
