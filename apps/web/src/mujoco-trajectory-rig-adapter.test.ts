import { describe, expect, it } from "vitest";
import {
  mujocoTrajectoryFrameToRigFrame,
  mujocoTrajectoryFramesToRigFrames,
  MujocoTrajectoryRigAdapterError,
  type MujocoExportedTrajectoryFrame
} from "./mujoco-trajectory-rig-adapter";

function frame(frameIndex: number, timeSeconds: number, yaw = 0): MujocoExportedTrajectoryFrame {
  const half = yaw / 2;
  return {
    frame_index: frameIndex,
    time_seconds: timeSeconds,
    body_local_poses: [
      { body_index: 0, name: "world", parent_index: -1, parent_name: null,
        position_m: [0, 0, 0], orientation_wxyz: [1, 0, 0, 0] },
      { body_index: 1, name: "pelvis", parent_index: 0, parent_name: "world",
        position_m: [0, 0, 0.9], orientation_wxyz: [Math.cos(half), 0, 0, Math.sin(half)] },
      { body_index: 2, name: "femur_r", parent_index: 1, parent_name: "pelvis",
        position_m: [0, -0.1, 0], orientation_wxyz: [1, 0, 0, 0] }
    ]
  };
}

describe("MuJoCo trajectory to RigSkeleton adapter", () => {
  it("preserves body order and hierarchy and converts WXYZ quaternions to XYZW", () => {
    const result = mujocoTrajectoryFrameToRigFrame(frame(0, 0, Math.PI / 2));
    expect(result.timestampMs).toBe(0);
    expect(result.skeleton.joints.map(joint => joint.name)).toEqual(["world", "pelvis", "femur_r"]);
    expect(result.skeleton.joints.map(joint => joint.parentIndex)).toEqual([-1, 0, 1]);
    expect(result.skeleton.joints[0].name).toBe("world");
    expect(result.skeleton.joints[1].quaternion[2]).toBeCloseTo(Math.SQRT1_2);
    expect(result.skeleton.joints[1].quaternion[3]).toBeCloseTo(Math.SQRT1_2);
  });

  it("uses the first frame as source reference and accepts increasing timestamps", () => {
    const result = mujocoTrajectoryFramesToRigFrames([frame(0, 0), frame(1, 0.01, 0.2), frame(2, 0.02, 0.4)]);
    expect(result.frames).toHaveLength(3);
    expect(result.sourceRest.joints[1].quaternion).toEqual([0, 0, 0, 1]);
    expect(result.frames[2].timestampMs).toBe(20);
  });

  it("rejects duplicate or non-monotonic timestamps and frame indices", () => {
    expect(() => mujocoTrajectoryFramesToRigFrames([frame(0, 0), frame(1, 0)])).toThrow(MujocoTrajectoryRigAdapterError);
    expect(() => mujocoTrajectoryFramesToRigFrames([frame(0, 0.1), frame(1, 0.05)])).toThrow(MujocoTrajectoryRigAdapterError);
    expect(() => mujocoTrajectoryFramesToRigFrames([frame(0, 0), frame(0, 0.01)])).toThrow(MujocoTrajectoryRigAdapterError);
  });

  it("rejects mismatched parent names, duplicate bodies, invalid quaternions and cycles", () => {
    const wrongParent = frame(0, 0);
    wrongParent.body_local_poses[2].parent_name = "world";
    expect(() => mujocoTrajectoryFrameToRigFrame(wrongParent)).toThrow(/parent_name/);
    const duplicate = frame(0, 0);
    duplicate.body_local_poses[2].name = "pelvis";
    expect(() => mujocoTrajectoryFrameToRigFrame(duplicate)).toThrow(/名称/);
    const badQuaternion = frame(0, 0);
    badQuaternion.body_local_poses[1].orientation_wxyz = [0, 0, 0, 0];
    expect(() => mujocoTrajectoryFrameToRigFrame(badQuaternion)).toThrow(/四元数/);
    const cycle = frame(0, 0);
    cycle.body_local_poses[0].parent_index = 2;
    cycle.body_local_poses[0].parent_name = "femur_r";
    expect(() => mujocoTrajectoryFrameToRigFrame(cycle)).toThrow(/根节点|循环/);
  });

  it("rejects topology changes and empty trajectories", () => {
    expect(() => mujocoTrajectoryFramesToRigFrames([])).toThrow(/至少需要一帧/);
    const changed = frame(1, 0.01);
    changed.body_local_poses[2].parent_index = 0;
    changed.body_local_poses[2].parent_name = "world";
    expect(() => mujocoTrajectoryFramesToRigFrames([frame(0, 0), changed])).toThrow(/拓扑/);
  });
});
