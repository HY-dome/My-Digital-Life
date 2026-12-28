import type { RigSkeleton } from "./rig-retargeter";

/** One body pose from tools/export_mujoco_trajectory.py schema_version=1. */
export type MujocoExportedBodyLocalPose = {
  body_index: number;
  name: string;
  parent_index: number;
  parent_name: string | null;
  position_m: [number, number, number];
  /** MuJoCo quaternion order is WXYZ; browser RigSkeleton uses XYZW. */
  orientation_wxyz: [number, number, number, number];
};

export type MujocoExportedTrajectoryFrame = {
  frame_index: number;
  time_seconds: number;
  body_local_poses: MujocoExportedBodyLocalPose[];
};

export type MujocoTrajectoryRigFrame = {
  frameIndex: number;
  timestampMs: number;
  skeleton: RigSkeleton;
};

export class MujocoTrajectoryRigAdapterError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "MujocoTrajectoryRigAdapterError";
  }
}

const finiteTuple = (value: unknown, length: number): value is number[] =>
  Array.isArray(value) && value.length === length &&
  value.every(item => typeof item === "number" && Number.isFinite(item));

/**
 * Converts one exported MuJoCo body-local pose frame to a hierarchy-preserving
 * RigSkeleton. It only changes quaternion storage order (WXYZ -> XYZW); it does
 * not retarget axes, infer anatomy, or claim compatibility with the MHR basis.
 */
export function mujocoTrajectoryFrameToRigFrame(
  frame: MujocoExportedTrajectoryFrame
): MujocoTrajectoryRigFrame {
  if (!frame || !Number.isInteger(frame.frame_index) || frame.frame_index < 0 ||
      !Number.isFinite(frame.time_seconds) || frame.time_seconds < 0 ||
      !Array.isArray(frame.body_local_poses) || frame.body_local_poses.length < 1) {
    throw new MujocoTrajectoryRigAdapterError("MuJoCo 轨迹帧头信息或 body_local_poses 无效");
  }

  const bodies = frame.body_local_poses;
  const names = new Set<string>();
  let roots = 0;
  const joints = bodies.map((body, index) => {
    if (!body || body.body_index !== index || typeof body.name !== "string" ||
        !body.name.trim() || names.has(body.name)) {
      throw new MujocoTrajectoryRigAdapterError(`MuJoCo body 索引/名称无效或重复：第 ${index} 项`);
    }
    names.add(body.name);
    if (!Number.isInteger(body.parent_index) || body.parent_index < -1 ||
        body.parent_index >= bodies.length || body.parent_index === index) {
      throw new MujocoTrajectoryRigAdapterError(`MuJoCo body ${body.name} 的 parent_index 无效`);
    }
    if (body.parent_index === -1) roots++;
    if ((body.parent_index === -1 && body.parent_name !== null) ||
        (body.parent_index >= 0 && bodies[body.parent_index]?.name !== body.parent_name)) {
      throw new MujocoTrajectoryRigAdapterError(`MuJoCo body ${body.name} 的 parent_name 与 parent_index 不一致`);
    }
    if (!finiteTuple(body.position_m, 3) || !finiteTuple(body.orientation_wxyz, 4)) {
      throw new MujocoTrajectoryRigAdapterError(`MuJoCo body ${body.name} 的局部姿态包含无效数值`);
    }
    const [w, x, y, z] = body.orientation_wxyz;
    const magnitude = Math.hypot(w, x, y, z);
    if (magnitude < 1e-8 || Math.abs(magnitude - 1) > 1e-3) {
      throw new MujocoTrajectoryRigAdapterError(`MuJoCo body ${body.name} 的 WXYZ 四元数未归一化`);
    }
    return {
      name: body.name,
      parentIndex: body.parent_index,
      position: [...body.position_m] as [number, number, number],
      quaternion: [x / magnitude, y / magnitude, z / magnitude, w / magnitude] as [number, number, number, number],
      scale: [1, 1, 1] as [number, number, number]
    };
  });
  if (roots !== 1) throw new MujocoTrajectoryRigAdapterError("MuJoCo body 层级必须且只能有一个根节点");

  const states = new Array(joints.length).fill(0);
  const visit = (index: number): void => {
    if (states[index] === 1) throw new MujocoTrajectoryRigAdapterError("MuJoCo body 层级存在循环");
    if (states[index] === 2) return;
    states[index] = 1;
    const parent = joints[index].parentIndex;
    if (parent !== -1) visit(parent);
    states[index] = 2;
  };
  joints.forEach((_, index) => visit(index));

  return {
    frameIndex: frame.frame_index,
    timestampMs: frame.time_seconds * 1000,
    skeleton: { joints }
  };
}

/** Builds source reference and current rigs after verifying identical body topology. */
export function mujocoTrajectoryFramesToRigFrames(
  frames: MujocoExportedTrajectoryFrame[]
): { sourceRest: RigSkeleton; frames: MujocoTrajectoryRigFrame[] } {
  if (!Array.isArray(frames) || frames.length === 0) {
    throw new MujocoTrajectoryRigAdapterError("MuJoCo 轨迹至少需要一帧");
  }
  const converted = frames.map(mujocoTrajectoryFrameToRigFrame);
  for (let index = 1; index < converted.length; index++) {
    const previous = converted[index - 1];
    const current = converted[index];
    if (current.timestampMs <= previous.timestampMs || current.frameIndex <= previous.frameIndex) {
      throw new MujocoTrajectoryRigAdapterError("MuJoCo 轨迹帧序号和时间戳必须严格递增");
    }
    if (current.skeleton.joints.length !== converted[0].skeleton.joints.length) {
      throw new MujocoTrajectoryRigAdapterError("MuJoCo 轨迹帧的 body 数量不一致");
    }
    current.skeleton.joints.forEach((joint, jointIndex) => {
      const rest = converted[0].skeleton.joints[jointIndex];
      if (joint.name !== rest.name || joint.parentIndex !== rest.parentIndex) {
        throw new MujocoTrajectoryRigAdapterError("MuJoCo 轨迹帧的 body 拓扑与首帧不一致");
      }
    });
  }
  return { sourceRest: converted[0].skeleton, frames: converted };
}
