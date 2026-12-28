import * as THREE from "three";
import { describe, expect, it } from "vitest";
import { mujocoTrajectoryToMhrTimestampedFrames } from "./mujoco-mhr-trajectory-adapter";
import type { MhrBodyPoseMappingAudit, MhrBodyPoseMapping } from "./mhr-body-pose-mapping-audit";
import type { MujocoExportedTrajectoryFrame } from "./mujoco-trajectory-rig-adapter";
import type { RigSkeleton } from "./rig-retargeter";

const identity: [number, number, number, number] = [0, 0, 0, 1];
function sourceFrame(frameIndex: number, timeSeconds: number, yaw: number): MujocoExportedTrajectoryFrame {
  const half = yaw / 2;
  return { frame_index: frameIndex, time_seconds: timeSeconds, body_local_poses: [
    { body_index: 0, name: "world", parent_index: -1, parent_name: "world",
      position_m: [0, 0, 0], orientation_wxyz: [1, 0, 0, 0] },
    { body_index: 1, name: "pelvis", parent_index: 0, parent_name: "world",
      position_m: [0, 0, 1], orientation_wxyz: [Math.cos(half), 0, 0, Math.sin(half)] },
    { body_index: 2, name: "femur_r", parent_index: 1, parent_name: "pelvis",
      position_m: [0, -0.1, 0], orientation_wxyz: [1, 0, 0, 0] }
  ] };
}
function targetRig(): RigSkeleton {
  return { joints: Array.from({ length: 127 }, (_, i) => ({
    name: i === 0 ? "mhr_root" : i === 1 ? "mhr_pelvis" : i === 2 ? "mhr_femur_r" : `mhr_${i}`,
    parentIndex: i === 0 ? -1 : i === 1 ? 0 : i === 2 ? 1 : 0,
    position: [0, 0, 0], quaternion: identity, scale: [1, 1, 1]
  })) };
}
function mapping(sourceBodyName: string, sourceParentBodyName: string,
  targetMhrJointName: string, targetParentMhrJointName: string): MhrBodyPoseMapping {
  return { sourceBodyName, sourceParentBodyName, targetMhrJointName, targetParentMhrJointName,
    sourceParentToTargetParentBasis: identity, sourceJointToTargetJointBasis: identity, translationScale: 1, allowTranslation: true,
    evidence: { sourceName: "synthetic fixture", sourceVersion: "1", sourceLocator: "fixture://mapping",
      method: "unit-test", reviewedAt: "2026-12-28", reviewer: "test", status: "verified" },
    validationStatus: "passed" };
}
const audit: MhrBodyPoseMappingAudit = {
  status: "ready", sourceBodyCount: 3, targetJointCount: 127, mappingCount: 2,
  verifiedMappingCount: 2, explicitlyUnmappedBodyCount: 0,
  mappings: [mapping("pelvis", "world", "mhr_pelvis", "mhr_root"),
    mapping("femur_r", "pelvis", "mhr_femur_r", "mhr_pelvis")],
  unmappedBodies: [], issues: [], execution: "not_executed"
};
describe("MuJoCo trajectory to MHR timestamped frames", () => {
  it("converts every source frame into a 127-joint timestamped target frame", () => {
    const result = mujocoTrajectoryToMhrTimestampedFrames({
      frames: [sourceFrame(0, 0, 0), sourceFrame(1, 0.01, Math.PI / 2)],
      targetRest: targetRig(), mappingAudit: audit
    });
    expect(result.status).toBe("converted");
    expect(result.sourceFrameCount).toBe(2);
    expect(result.targetJointCount).toBe(127);
    expect(result.mappedBodyCount).toBe(2);
    expect(result.untouchedTargetJointCount).toBe(125);
    expect(result.frames.map(frame => frame.timestampMs)).toEqual([0, 10]);
    expect(result.frames[0].skeleton.joints).toHaveLength(127);
    expect(result.frames[1].skeleton.joints[1].quaternion[2]).toBeCloseTo(Math.SQRT1_2);
  });
  it("refuses incomplete mappings and invalid source trajectory order", () => {
    expect(() => mujocoTrajectoryToMhrTimestampedFrames({
      frames: [sourceFrame(0, 0, 0)], targetRest: targetRig(),
      mappingAudit: { ...audit, status: "incomplete" }
    })).toThrow(/ready/);
    expect(() => mujocoTrajectoryToMhrTimestampedFrames({
      frames: [sourceFrame(1, 0.01, 0), sourceFrame(0, 0, 0)],
      targetRest: targetRig(), mappingAudit: audit
    })).toThrow(/严格递增/);
  });
});
