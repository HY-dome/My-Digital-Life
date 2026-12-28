import { describe, expect, it } from "vitest";
import { auditMhrBiomechanicalJointMappings, type MhrBiomechanicalJointMapping } from "./mhr-biomechanical-joint-mapping-audit";
import type { RigSkeleton } from "./rig-retargeter";
import type { SkeletonJointDefinition } from "./human-skeleton-hierarchy";

const identity = { x: 0, y: 0, z: 0, w: 1 };
function makeSource(): SkeletonJointDefinition[] {
  return [
    { joint_id: "pelvis", parent_joint_id: null, local_position_m: { x: 0, y: 0, z: 0 }, local_orientation: identity },
    { joint_id: "hip_l", parent_joint_id: "pelvis", local_position_m: { x: 0, y: 0.1, z: 0 }, local_orientation: identity }
  ];
}
function makeMhr(): RigSkeleton {
  return { joints: Array.from({ length: 127 }, (_, index) => ({
    name: index === 0 ? "body_world" : `joint_${index}`,
    parentIndex: index === 0 ? -1 : index - 1,
    position: [0, 0, 0], quaternion: [0, 0, 0, 1], scale: [1, 1, 1]
  })) };
}
function mapping(overrides: Partial<MhrBiomechanicalJointMapping> = {}): MhrBiomechanicalJointMapping {
  return {
    sourceJointId: "hip_l",
    targetMhrJointName: "joint_1",
    axisLocal: { x: 0, y: 0, z: 1 },
    minimumAngleRadians: -1,
    maximumAngleRadians: 1,
    coordinateFrame: "source_joint_local",
    sourceToTargetBasis: [0, 0, 0, 1],
    evidence: {
      sourceName: "Synthetic test fixture",
      sourceVersion: "test-1",
      sourceLocator: "fixture://hip_l",
      method: "unit-test-only",
      reviewedAt: "2026-12-28",
      reviewer: "test",
      status: "verified"
    },
    validationStatus: "passed",
    ...overrides
  };
}


function validMappings(): MhrBiomechanicalJointMapping[] {
  return [
    mapping({ sourceJointId: "pelvis", targetMhrJointName: "body_world" }),
    mapping({ sourceJointId: "hip_l", targetMhrJointName: "joint_1" })
  ];
}

describe("MHR biomechanical joint mapping audit", () => {
  it("does not treat an empty manifest as an approved mapping set", () => {
    const result = auditMhrBiomechanicalJointMappings({
      sourceSkeleton: makeSource(), targetMhrRig: makeMhr(), mappings: []
    });
    expect(result.status).toBe("incomplete");
    expect(result.verifiedMappingCount).toBe(0);
    expect(result.issues.map(issue => issue.code)).toContain("MAPPINGS_EMPTY");
  });

  it("accepts a fully documented, independently validated explicit mapping", () => {
    const result = auditMhrBiomechanicalJointMappings({
      sourceSkeleton: makeSource(), targetMhrRig: makeMhr(), mappings: validMappings()
    });
    expect(result.status).toBe("ready");
    expect(result.verifiedMappingCount).toBe(2);
    expect(result.execution).toBe("not_executed");
  });

  it("does not infer or approve mappings with missing provenance or validation", () => {
    const item = mapping({
      evidence: { ...mapping().evidence, status: "unverified" },
      validationStatus: "pending"
    });
    const result = auditMhrBiomechanicalJointMappings({
      sourceSkeleton: makeSource(), targetMhrRig: makeMhr(), mappings: [validMappings()[0], item]
    });
    expect(result.status).toBe("incomplete");
    expect(result.verifiedMappingCount).toBe(1);
    expect(result.issues.map(issue => issue.code)).toContain("PROVENANCE_UNVERIFIED");
    expect(result.issues.map(issue => issue.code)).toContain("VALIDATION_NOT_PASSED");
  });

  it("rejects duplicate, unknown, malformed axes and invalid limits", () => {
    const result = auditMhrBiomechanicalJointMappings({
      sourceSkeleton: makeSource(),
      targetMhrRig: makeMhr(),
      mappings: [
        mapping({ targetMhrJointName: "not_a_mhr_joint" }),
        mapping({ sourceJointId: "unknown" }),
        mapping({ sourceJointId: "pelvis", targetMhrJointName: "joint_2", axisLocal: { x: 0, y: 0, z: 2 } }),
        mapping({ sourceJointId: "pelvis", targetMhrJointName: "joint_3", minimumAngleRadians: 1, maximumAngleRadians: -1 })
      ]
    });
    expect(result.status).toBe("invalid");
    expect(result.issues.map(issue => issue.code)).toContain("TARGET_JOINT_NOT_FOUND");
    expect(result.issues.map(issue => issue.code)).toContain("SOURCE_JOINT_NOT_FOUND");
    expect(result.issues.map(issue => issue.code)).toContain("AXIS_INVALID");
    expect(result.issues.map(issue => issue.code)).toContain("ANGLE_LIMITS_INVALID");
  });

  it("rejects non-127 target rigs and duplicate target assignment", () => {
    const target = makeMhr();
    target.joints.pop();
    const invalidRig = auditMhrBiomechanicalJointMappings({
      sourceSkeleton: makeSource(), targetMhrRig: target, mappings: validMappings()
    });
    expect(invalidRig.status).toBe("invalid");
    const duplicate = auditMhrBiomechanicalJointMappings({
      sourceSkeleton: makeSource(),
      targetMhrRig: makeMhr(),
      mappings: [validMappings()[0], validMappings()[1], mapping({ sourceJointId: "hip_l", targetMhrJointName: "joint_1" })]
    });
    expect(duplicate.status).toBe("invalid");
    expect(duplicate.issues.map(issue => issue.code)).toContain("TARGET_JOINT_DUPLICATED");
  });

  it("rejects a missing or non-normalized source-to-target coordinate basis", () => {
    const result = auditMhrBiomechanicalJointMappings({
      sourceSkeleton: makeSource(),
      targetMhrRig: makeMhr(),
      mappings: validMappings().map(item => ({ ...item, sourceToTargetBasis: [0, 0, 0, 2] as [number, number, number, number] }))
    });
    expect(result.status).toBe("invalid");
    expect(result.issues.map(issue => issue.code)).toContain("BASIS_TRANSFORM_INVALID");
  });

  it("rejects mappings that do not preserve the source parent hierarchy", () => {
    const result = auditMhrBiomechanicalJointMappings({
      sourceSkeleton: makeSource(),
      targetMhrRig: makeMhr(),
      mappings: [mapping({ sourceJointId: "hip_l", targetMhrJointName: "joint_2" })]
    });
    expect(result.status).toBe("invalid");
    expect(result.issues.map(issue => issue.code)).toContain("MAPPING_PARENT_MISMATCH");
  });

  it("rejects a source joint identifier duplicated in the source skeleton", () => {
    const source = makeSource();
    source.push({ ...source[1] });
    const result = auditMhrBiomechanicalJointMappings({
      sourceSkeleton: source, targetMhrRig: makeMhr(), mappings: validMappings()
    });
    expect(result.status).toBe("invalid");
    expect(result.issues.map(issue => issue.code)).toContain("SOURCE_JOINT_ID_INVALID");
  });
});


describe("MHR biomechanical provenance integrity", () => {
  it("rejects free-form review dates that are not valid ISO dates or zoned timestamps", () => {
    const invalid = validMappings().map(item => ({
      ...item,
      evidence: { ...item.evidence, reviewedAt: "reviewed recently" }
    }));
    const result = auditMhrBiomechanicalJointMappings({
      sourceSkeleton: makeSource(), targetMhrRig: makeMhr(), mappings: invalid
    });
    expect(result.status).toBe("incomplete");
    expect(result.verifiedMappingCount).toBe(0);
    expect(result.issues.map(issue => issue.code)).toContain("REVIEW_TIMESTAMP_INVALID");
  });

  it("rejects malformed source hashes while preserving date-only ISO review records", () => {
    const invalid = validMappings().map(item => ({
      ...item,
      evidence: { ...item.evidence, sourceSha256: "not-a-sha256" }
    }));
    const result = auditMhrBiomechanicalJointMappings({
      sourceSkeleton: makeSource(), targetMhrRig: makeMhr(), mappings: invalid
    });
    expect(result.status).toBe("incomplete");
    expect(result.verifiedMappingCount).toBe(0);
    expect(result.issues.map(issue => issue.code)).toContain("SOURCE_SHA256_INVALID");
  });

  it("accepts ISO timestamps with timezone offsets and fractional seconds", () => {
    for (const reviewedAt of [
      "2026-12-28T09:30:00+08:00",
      "2026-12-28T01:30:00.123456Z"
    ]) {
      const mappings = validMappings().map(item => ({
        ...item,
        evidence: { ...item.evidence, reviewedAt }
      }));
      const result = auditMhrBiomechanicalJointMappings({
        sourceSkeleton: makeSource(), targetMhrRig: makeMhr(), mappings
      });
      expect(result.status).toBe("ready");
      expect(result.verifiedMappingCount).toBe(2);
    }
  });
});
