import { describe, expect, it } from "vitest";
import {
  createMhrBodyPoseMappingReviewDocument,
  parseMhrBodyPoseMappingReviewDocumentJson,
  validateMhrBodyPoseMappingReviewDocument
} from "./mhr-body-pose-mapping-review-document";
import type { MhrBodyPoseMappingTemplate } from "./mhr-body-pose-mapping-template";

const template: MhrBodyPoseMappingTemplate = {
  schema_version: 1,
  source_model: {
    name: "MS-Human-700", version: "MuJoCo 3.16.0", model_file: "MS-Human-700.xml",
    commit: "2d686957aefd5739cf4d2859a6acfd94c8f84400", sha256: "a".repeat(64)
  },
  source_reference_pose: "first_exported_keyframe_requires_review",
  target_rig: {
    joint_count: 127,
    joints: Array.from({ length: 127 }, (_, index) => ({
      index, name: index === 0 ? "root" : `joint_${index}`,
      parent_index: index === 0 ? -1 : (index === 2 ? 1 : 0),
      parent_name: index === 0 ? null : (index === 2 ? "joint_1" : "root"),
      position: [0, 0, 0], quaternion: [0, 0, 0, 1], scale: [1, 1, 1]
    }))
  },
  source_body_inventory: [
    { bodyName: "world", parentBodyName: null, jointNames: [],
      restLocalPositionM: [0, 0, 0], restLocalQuaternion: [0, 0, 0, 1],
      disposition: "pending_manual_review", review_reason: "root" },
    { bodyName: "pelvis", parentBodyName: "world", jointNames: ["pelvis_tx"],
      restLocalPositionM: [0, 0, 1], restLocalQuaternion: [0, 0, 0, 1],
      disposition: "pending_manual_review", review_reason: "review" },
    { bodyName: "femur_r", parentBodyName: "pelvis", jointNames: ["hip_flexion_r"],
      restLocalPositionM: [0, -0.1, 0], restLocalQuaternion: [0, 0, 0, 1],
      disposition: "pending_manual_review", review_reason: "review" }
  ],
  mappings: [],
  rules: ["no inference"]
};

const validMapping = (sourceBodyName: string, sourceParentBodyName: string,
  targetMhrJointName: string, targetParentMhrJointName: string | null) => ({
  sourceBodyName, sourceParentBodyName, targetMhrJointName, targetParentMhrJointName,
  sourceParentToTargetParentBasis: [0, 0, 0, 1] as [number, number, number, number],
  sourceJointToTargetJointBasis: [0, 0, 0, 1] as [number, number, number, number],
  translationScale: 1, allowTranslation: false,
  evidence: {
    sourceName: "synthetic fixture", sourceVersion: "1", sourceLocator: "test fixture",
    method: "synthetic only", reviewedAt: "2026-12-28T00:00:00Z",
    reviewer: "test", status: "verified" as const
  },
  validationStatus: "passed" as const,
  validationNotes: ["synthetic fixture only"]
});

describe("MHR body-pose mapping review document", () => {
  it("creates an editable empty review document from the generated worksheet", () => {
    const document = createMhrBodyPoseMappingReviewDocument(template, { fixture: true });
    expect(document.mappings).toEqual([]);
    expect(document.explicitly_unmapped_bodies).toEqual([]);
    expect(document.target_rig.joints).toHaveLength(127);
    const parsed = validateMhrBodyPoseMappingReviewDocument(document);
    expect(parsed.audit.status).toBe("incomplete");
    expect(parsed.audit.issues.some(issue => issue.code === "SOURCE_BODY_DISPOSITION_MISSING")).toBe(true);
    expect(parsed.document.source_reference_pose).toBe("first_exported_keyframe_requires_review");
  });

  it("round-trips an explicitly completed synthetic review and returns ready audit", () => {
    const document = createMhrBodyPoseMappingReviewDocument(template);
    document.mappings = [
      validMapping("pelvis", "world", "joint_1", "root"),
      validMapping("femur_r", "pelvis", "joint_2", "joint_1")
    ];
    const parsed = parseMhrBodyPoseMappingReviewDocumentJson(JSON.stringify(document));
    expect(parsed.audit.status).toBe("ready");
    expect(parsed.audit.verifiedMappingCount).toBe(2);
  });

  it("rejects malformed JSON and invalid schema", () => {
    expect(() => parseMhrBodyPoseMappingReviewDocumentJson("{")).toThrow(/有效 JSON/);
    expect(() => validateMhrBodyPoseMappingReviewDocument({ schema_version: 2 })).toThrow(/schema_version=1/);
  });

  it("rejects malformed target rig hierarchy and basis values", () => {
    const document = createMhrBodyPoseMappingReviewDocument(template);
    document.target_rig.joints[0].parent_index = 1;
    expect(() => validateMhrBodyPoseMappingReviewDocument(document)).toThrow(/parent_name/);
  });

  it("rejects a mapping whose source/target parent declarations do not match", () => {
    const document = createMhrBodyPoseMappingReviewDocument(template);
    document.mappings = [
      validMapping("pelvis", "femur_r", "joint_1", "root")
    ];
    expect(() => validateMhrBodyPoseMappingReviewDocument(document)).toThrow(/无效/);
  });

  it("rejects a source-to-target mapping whose parent chain is not closed", () => {
    const document = createMhrBodyPoseMappingReviewDocument(template);
    document.mappings = [
      validMapping("pelvis", "world", "joint_1", "root"),
      validMapping("femur_r", "pelvis", "joint_2", "root")
    ];
    expect(() => validateMhrBodyPoseMappingReviewDocument(document)).toThrow(/MAPPING_PARENT_CLOSURE_INVALID/);
  });

  it("rejects a non-normalized mapping basis quaternion", () => {
    const document = createMhrBodyPoseMappingReviewDocument(template);
    const mapping = validMapping("pelvis", "world", "joint_1", "root");
    mapping.sourceJointToTargetJointBasis = [0, 0, 0, 2];
    document.mappings = [mapping];
    expect(() => validateMhrBodyPoseMappingReviewDocument(document)).toThrow(/未归一化/);
  });

  it("rejects a non-positive target joint scale", () => {
    const document = createMhrBodyPoseMappingReviewDocument(template);
    document.target_rig.joints[8].scale = [1, 0, 1];
    expect(() => validateMhrBodyPoseMappingReviewDocument(document)).toThrow(/无效/);
  });

  it("requires every non-world source body to be mapped or explicitly unmapped", () => {
    const document = createMhrBodyPoseMappingReviewDocument(template);
    document.explicitly_unmapped_bodies = [
      { sourceBodyName: "pelvis", reason: "needs anatomical review" },
      { sourceBodyName: "femur_r", reason: "needs anatomical review" }
    ];
    const parsed = validateMhrBodyPoseMappingReviewDocument(document);
    expect(parsed.audit.status).toBe("incomplete");
    expect(parsed.audit.explicitlyUnmappedBodyCount).toBe(2);
    expect(parsed.audit.issues).toHaveLength(0);
  });
});
