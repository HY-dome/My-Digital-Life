import { describe, expect, it } from "vitest";
import { createMhrNativeFramesFromBiomechanicalTrajectory, createMhrNativeFramesFromCompletedRevoluteTrajectory } from "./mhr-biomechanical-trajectory-adapter";
import type { MhrBiomechanicalJointMapping } from "./mhr-biomechanical-joint-mapping-audit";
import type { RigSkeleton } from "./rig-retargeter";
import type { SkeletonJointDefinition } from "./human-skeleton-hierarchy";

const identity = { x: 0, y: 0, z: 0, w: 1 };
const sourceSkeleton: SkeletonJointDefinition[] = [
  { joint_id: "pelvis", parent_joint_id: null, local_position_m: { x: 0, y: 0, z: 0 }, local_orientation: identity },
  { joint_id: "hip_l", parent_joint_id: "pelvis", local_position_m: { x: 0, y: 0.1, z: 0 }, local_orientation: identity }
];
const targetMhrRig: RigSkeleton = {
  joints: Array.from({ length: 127 }, (_, index) => ({
    name: index === 0 ? "body_world" : `joint_${index}`,
    parentIndex: index === 0 ? -1 : index - 1,
    position: [0, 0, 0], quaternion: [0, 0, 0, 1], scale: [1, 1, 1]
  }))
};
function mapping(sourceJointId: string, targetMhrJointName: string, axisLocal = { x: 1, y: 0, z: 0 },
  sourceToTargetBasis: [number, number, number, number] = [0, 0, 0, 1]): MhrBiomechanicalJointMapping {
  return {
    sourceJointId, targetMhrJointName, axisLocal,
    minimumAngleRadians: -1, maximumAngleRadians: 1,
    coordinateFrame: "source_joint_local", sourceToTargetBasis,
    evidence: {
      sourceName: "Synthetic adapter fixture", sourceVersion: "test-1",
      sourceLocator: `fixture://${sourceJointId}`, method: "unit-test-only",
      reviewedAt: "2026-12-28", reviewer: "test", status: "verified"
    },
    validationStatus: "passed"
  };
}
const mappings = [
  mapping("pelvis", "body_world", { x: 0, y: 0, z: 1 }),
  mapping("hip_l", "joint_1", { x: 1, y: 0, z: 0 }, [0, 0, Math.SQRT1_2, Math.SQRT1_2])
];
const base = {
  trajectoryStatus: "completed" as const,
  startTimestampMs: 1000,
  sourceSkeleton, targetMhrRig, mappings,
  trajectoryCoordinateOrder: ["pelvis", "hip_l"],
  trajectoryFrames: [
    { generalized_position_radians: [0, 0.1] },
    { generalized_position_radians: [0, 0.2] }
  ],
  elapsedSecondsPerFrame: [0.01, 0.02]
};

describe("MHR biomechanical trajectory adapter", () => {
  it("converts an explicitly ordered completed trajectory into timestamped MHR-native frames", () => {
    const result = createMhrNativeFramesFromBiomechanicalTrajectory(base);
    expect(result.frames).toHaveLength(2);
    expect(result.first_timestamp_ms).toBe(1010);
    expect(result.last_timestamp_ms).toBe(1030);
    expect(result.frames[0].skeleton.joints).toHaveLength(127);
    expect(result.frames[0].skeleton.joints[1].name).toBe("joint_1");
    expect(result.frames[0].skeleton.joints[1].quaternion[1]).toBeCloseTo(Math.sin(0.05), 6);
    expect(result.sourceCoordinateOrder).toEqual(["pelvis", "hip_l"]);
    expect(result.targetCoordinateOrder).toEqual(["mhr:body_world", "mhr:joint_1"]);
    expect(result.execution).toBe("not_executed");
  });

  it("rejects aborted trajectories and mismatched coordinate order", () => {
    expect(() => createMhrNativeFramesFromBiomechanicalTrajectory({
      ...base, trajectoryStatus: "aborted"
    })).toThrow(/完整完成/);
    expect(() => createMhrNativeFramesFromBiomechanicalTrajectory({
      ...base, trajectoryCoordinateOrder: ["hip_l", "pelvis"]
    })).toThrow(/顺序必须与通过审核/);
  });

  it("rejects invalid trajectory dimensions and missing audited angle values", () => {
    expect(() => createMhrNativeFramesFromBiomechanicalTrajectory({
      ...base,
      trajectoryFrames: [{ generalized_position_radians: [0] }],
      elapsedSecondsPerFrame: [0.01]
    })).toThrow(/维度/);
    expect(() => createMhrNativeFramesFromBiomechanicalTrajectory({
      ...base,
      trajectoryFrames: [{ generalized_position_radians: [0, 2] }],
      elapsedSecondsPerFrame: [0.01]
    })).toThrow(/超出审核限位/);
  });

  it("directly adapts completed revolute-chain integration output using each recorded step duration", () => {
    const result = createMhrNativeFramesFromCompletedRevoluteTrajectory({
      trajectory: {
        status: "completed",
        completed_frames: [
          { generalized_position_radians: [0, 0.1], elapsed_seconds: 0.01 },
          { generalized_position_radians: [0, 0.2], elapsed_seconds: 0.02 }
        ]
      },
      startTimestampMs: 1000, sourceSkeleton, targetMhrRig, mappings,
      trajectoryCoordinateOrder: ["pelvis", "hip_l"]
    });
    expect(result.frames).toHaveLength(2);
    expect(result.first_timestamp_ms).toBe(1010);
    expect(result.last_timestamp_ms).toBe(1030);
  });

  it("refuses to convert an aborted or empty dynamics result", () => {
    expect(() => createMhrNativeFramesFromCompletedRevoluteTrajectory({
      trajectory: { status: "aborted", completed_frames: [] },
      startTimestampMs: 1000, sourceSkeleton, targetMhrRig, mappings,
      trajectoryCoordinateOrder: ["pelvis", "hip_l"]
    })).toThrow(/完整完成/);
    expect(() => createMhrNativeFramesFromCompletedRevoluteTrajectory({
      trajectory: { status: "completed", completed_frames: [] },
      startTimestampMs: 1000, sourceSkeleton, targetMhrRig, mappings,
      trajectoryCoordinateOrder: ["pelvis", "hip_l"]
    })).toThrow(/没有可转换/);
  });
});
