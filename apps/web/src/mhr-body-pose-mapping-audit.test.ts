import { describe, expect, it } from "vitest";
import { auditMhrBodyPoseMappings, type MhrBodyPoseMapping, type MhrBodyPoseSourceBody } from "./mhr-body-pose-mapping-audit";
import type { RigSkeleton } from "./rig-retargeter";

const identity: [number, number, number, number] = [0, 0, 0, 1];
const sourceBodies: MhrBodyPoseSourceBody[] = [
  { bodyName: "world", parentBodyName: null, jointNames: [], restLocalPositionM: [0, 0, 0], restLocalQuaternion: identity },
  { bodyName: "pelvis", parentBodyName: "world", jointNames: ["pelvis_tz", "pelvis_ty", "pelvis_tx", "pelvis_tilt", "pelvis_list", "pelvis_rotation"], restLocalPositionM: [0, 0, 0.95], restLocalQuaternion: identity },
  { bodyName: "femur_r", parentBodyName: "pelvis", jointNames: ["hip_flexion_r", "hip_adduction_r", "hip_rotation_r"], restLocalPositionM: [0, -0.08, 0.07], restLocalQuaternion: identity },
  { bodyName: "rib1_R", parentBodyName: "torso", jointNames: [], restLocalPositionM: [0, 0, 0], restLocalQuaternion: identity },
  { bodyName: "torso", parentBodyName: "pelvis", jointNames: [], restLocalPositionM: [0, 0.1, 0], restLocalQuaternion: identity }
];
const targetRig: RigSkeleton = { joints: Array.from({ length: 127 }, (_, index) => ({
  name: index === 0 ? "body_world" : index === 1 ? "pelvis" : index === 2 ? "femur_r" : "mhr_joint_" + index,
  parentIndex: index === 0 ? -1 : index === 1 ? 0 : index === 2 ? 1 : 0,
  position: [0, 0, 0], quaternion: [0, 0, 0, 1], scale: [1, 1, 1]
})) };
function mapping(sourceBodyName: string, sourceParentBodyName: string, targetMhrJointName: string,
  targetParentMhrJointName: string | null): MhrBodyPoseMapping {
  return {
    sourceBodyName, sourceParentBodyName, targetMhrJointName, targetParentMhrJointName,
    sourceParentToTargetParentBasis: identity, sourceJointToTargetJointBasis: identity, translationScale: 1, allowTranslation: false,
    evidence: { sourceName: "Synthetic body-pose fixture", sourceVersion: "fixture-1",
      sourceLocator: "fixture://" + sourceBodyName, method: "synthetic-test-only",
      reviewedAt: "2026-12-28", reviewer: "test", status: "verified" },
    validationStatus: "passed"
  };
}
const mappings = [mapping("pelvis", "world", "pelvis", "body_world"), mapping("femur_r", "pelvis", "femur_r", "pelvis")];
const unmappedBodies = [
  { sourceBodyName: "torso", reason: "合成测试：暂不映射" },
  { sourceBodyName: "rib1_R", reason: "合成测试：暂不映射" }
];

describe("MHR body-pose mapping audit", () => {
  it("accepts explicit parent-aware mappings and allows multiple DOFs on one body", () => {
    const result = auditMhrBodyPoseMappings({ sourceBodies, targetMhrRestRig: targetRig, mappings, unmappedBodies });
    expect(result.status).toBe("ready");
    expect(result.verifiedMappingCount).toBe(2);
    expect(result.explicitlyUnmappedBodyCount).toBe(2);
  });
  it("requires every non-world source body to be mapped or explicitly marked unmapped", () => {
    const result = auditMhrBodyPoseMappings({ sourceBodies, targetMhrRestRig: targetRig, mappings, unmappedBodies: unmappedBodies.slice(0, 1) });
    expect(result.status).toBe("incomplete");
    expect(result.issues.some(issue => issue.code === "SOURCE_BODY_DISPOSITION_MISSING" && issue.message.includes("rib1_R"))).toBe(true);
  });
  it("rejects source or target parent mismatches and non-normalized basis quaternions", () => {
    const bad = mappings.map(item => ({ ...item }));
    bad[1] = { ...bad[1], sourceParentBodyName: "world", targetParentMhrJointName: "body_world", sourceParentToTargetParentBasis: [0, 0, 0, 2] };
    const result = auditMhrBodyPoseMappings({ sourceBodies, targetMhrRestRig: targetRig, mappings: bad, unmappedBodies });
    expect(result.status).toBe("invalid");
    expect(result.issues.some(issue => issue.code === "SOURCE_PARENT_MISMATCH")).toBe(true);
    expect(result.issues.some(issue => issue.code === "TARGET_PARENT_MISMATCH")).toBe(true);
    expect(result.issues.some(issue => issue.code === "BASIS_INVALID")).toBe(true);
  });
  it("rejects duplicate target mappings and requires an exact 127-joint target rig", () => {
    const duplicate = [...mappings, mapping("torso", "pelvis", "pelvis", "body_world")];
    const duplicateResult = auditMhrBodyPoseMappings({ sourceBodies, targetMhrRestRig: targetRig, mappings: duplicate,
      unmappedBodies: [{ sourceBodyName: "rib1_R", reason: "not mapped" }] });
    expect(duplicateResult.status).toBe("invalid");
    expect(duplicateResult.issues.some(issue => issue.code === "TARGET_JOINT_DUPLICATED")).toBe(true);
    const shortRig = { joints: targetRig.joints.slice(0, 126) };
    const shortResult = auditMhrBodyPoseMappings({ sourceBodies, targetMhrRestRig: shortRig, mappings, unmappedBodies });
    expect(shortResult.status).toBe("invalid");
  });
  it("rejects invalid source hierarchy and missing provenance evidence", () => {
    const brokenSource = sourceBodies.map(item => ({ ...item }));
    brokenSource[1] = { ...brokenSource[1], parentBodyName: "missing" };
    const brokenMappings = mappings.map(item => ({ ...item }));
    brokenMappings[0] = { ...brokenMappings[0], evidence: { ...brokenMappings[0].evidence, status: "unverified" } };
    const result = auditMhrBodyPoseMappings({ sourceBodies: brokenSource, targetMhrRestRig: targetRig,
      mappings: brokenMappings, unmappedBodies });
    expect(result.status).toBe("invalid");
    expect(result.issues.some(issue => issue.code === "SOURCE_PARENT_MISSING")).toBe(true);
    expect(result.issues.some(issue => issue.code === "PROVENANCE_UNVERIFIED")).toBe(true);
  });
});
