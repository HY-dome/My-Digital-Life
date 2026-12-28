import * as THREE from "three";
import { describe, expect, it } from "vitest";
import { retargetMujocoBodyPoseToMhrRig, MujocoMhrBodyPoseRetargetError } from "./mujoco-mhr-body-pose-retargeter";
import type { MhrBodyPoseMappingAudit, MhrBodyPoseMapping } from "./mhr-body-pose-mapping-audit";
import type { RigSkeleton } from "./rig-retargeter";

const identity: [number, number, number, number] = [0, 0, 0, 1];
function sourceRig(yaw = 0, x = 0): RigSkeleton {
  const q = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1), yaw).toArray() as [number, number, number, number];
  return { joints: [
    { name: "world", parentIndex: -1, position: [0, 0, 0], quaternion: identity, scale: [1, 1, 1] },
    { name: "pelvis", parentIndex: 0, position: [x, 0, 1], quaternion: q, scale: [1, 1, 1] },
    { name: "femur_r", parentIndex: 1, position: [0, -0.1, 0], quaternion: identity, scale: [1, 1, 1] }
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
describe("MuJoCo to MHR body-pose retargeter", () => {
  it("applies explicit source local pose deltas and leaves unmapped MHR joints at rest", () => {
    const result = retargetMujocoBodyPoseToMhrRig({ sourceRest: sourceRig(),
      sourceCurrent: sourceRig(Math.PI / 2, 0.2), targetRest: targetRig(), mappingAudit: audit });
    expect(result.execution).toBe("executed"); expect(result.mappedBodyCount).toBe(2);
    expect(result.untouchedTargetJointCount).toBe(125);
    expect(result.targetCurrent.joints[1].quaternion[2]).toBeCloseTo(Math.SQRT1_2);
    expect(result.targetCurrent.joints[1].quaternion[3]).toBeCloseTo(Math.SQRT1_2);
    expect(result.targetCurrent.joints[1].position[0]).toBeCloseTo(0.2);
    expect(result.targetCurrent.joints[3].quaternion).toEqual(identity);
  });
  it("uses each mapping's own coordinate basis", () => {
    const rotated = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), Math.PI / 2)
      .toArray() as [number, number, number, number];
    const perMappingAudit = { ...audit, mappings: audit.mappings.map((item, index) =>
      index === 1 ? { ...item, sourceJointToTargetJointBasis: rotated } : item) };
    const current = sourceRig(0, 0);
    current.joints[2].quaternion = new THREE.Quaternion()
      .setFromAxisAngle(new THREE.Vector3(0, 0, 1), Math.PI / 2)
      .toArray() as [number, number, number, number];
    const result = retargetMujocoBodyPoseToMhrRig({ sourceRest: sourceRig(),
      sourceCurrent: current, targetRest: targetRig(), mappingAudit: perMappingAudit });
    expect(result.mappedBodyCount).toBe(2);
    expect(result.targetCurrent.joints[2].quaternion[1]).toBeCloseTo(-Math.SQRT1_2);
    expect(result.targetCurrent.joints[2].quaternion[3]).toBeCloseTo(Math.SQRT1_2);
  });
  it("refuses incomplete mapping audits", () => {
    expect(() => retargetMujocoBodyPoseToMhrRig({ sourceRest: sourceRig(), sourceCurrent: sourceRig(),
      targetRest: targetRig(), mappingAudit: { ...audit, status: "incomplete" } }))
      .toThrow(MujocoMhrBodyPoseRetargetError);
  });
  it("rejects non-closed mapped parent relationships", () => {
    const broken = { ...audit, mappings: [mapping("pelvis", "world", "mhr_3", "mhr_root"),
      mapping("femur_r", "pelvis", "mhr_femur_r", "mhr_pelvis")] };
    expect(() => retargetMujocoBodyPoseToMhrRig({ sourceRest: sourceRig(), sourceCurrent: sourceRig(),
      targetRest: targetRig(), mappingAudit: broken })).toThrow(/父子关系不闭合/);
  });
  it("rejects source topology changes and malformed target rigs", () => {
    const changed = sourceRig(); changed.joints[2].parentIndex = 0;
    expect(() => retargetMujocoBodyPoseToMhrRig({ sourceRest: sourceRig(), sourceCurrent: changed,
      targetRest: targetRig(), mappingAudit: audit })).toThrow(/拓扑不一致/);
    const short = { joints: targetRig().joints.slice(0, 126) };
    expect(() => retargetMujocoBodyPoseToMhrRig({ sourceRest: sourceRig(), sourceCurrent: sourceRig(),
      targetRest: short, mappingAudit: audit })).toThrow(/127 关节/);
  });
});
