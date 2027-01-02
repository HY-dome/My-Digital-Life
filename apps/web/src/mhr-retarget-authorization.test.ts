import { describe, expect, it } from "vitest";
import type { RigSkeleton } from "./rig-retargeter";
import {
  createMhrRetargetAuthorization,
  fingerprintMhrTargetRigSha256,
  validateMhrRetargetAuthorization,
  sha256Bytes
} from "./mhr-retarget-authorization";

const modelBytes = new TextEncoder().encode("fixture model bytes");
const referencePoseBytes = new TextEncoder().encode("fixture reference pose bytes");
function rig(): RigSkeleton {
  return {
    joints: Array.from({ length: 127 }, (_, index) => ({
      name: `mhr_${index}`,
      parentIndex: index === 0 ? -1 : index - 1,
      position: [0, index === 0 ? 0 : 0.01, 0] as [number, number, number],
      quaternion: [0, 0, 0, 1] as [number, number, number, number],
      scale: [1, 1, 1] as [number, number, number]
    }))
  };
}
async function reviewDocument(names: string[]): Promise<string> {
  const target = rig();
  const sourceBodies = [
    { bodyName: "world", parentBodyName: null, jointNames: [], restLocalPositionM: [0, 0, 0], restLocalQuaternion: [0, 0, 0, 1], disposition: "pending_manual_review", review_reason: "world root" },
    ...names.map((_, index) => ({
      bodyName: `source_${index}`,
      parentBodyName: index === 0 ? "world" : `source_${index - 1}`,
      jointNames: [`joint_${index}`],
      restLocalPositionM: [0, 0, 0],
      restLocalQuaternion: [0, 0, 0, 1],
      disposition: "pending_manual_review",
      review_reason: "reviewed fixture"
    }))
  ];
  const mappings = names.map((name, index) => ({
    sourceBodyName: `source_${index}`,
    sourceParentBodyName: index === 0 ? "world" : `source_${index - 1}`,
    targetMhrJointName: name,
    targetParentMhrJointName: index === 0 ? "mhr_0" : names[index - 1],
    sourceParentToTargetParentBasis: [0, 0, 0, 1],
    sourceJointToTargetJointBasis: [0, 0, 0, 1],
    translationScale: 1,
    allowTranslation: false,
    evidence: { sourceName: "fixture", sourceVersion: "1", sourceLocator: "fixture://source", method: "test", reviewedAt: "2026-12-30T00:00:00.000Z", reviewer: "test", status: "verified" },
    validationStatus: "passed"
  }));
  return JSON.stringify({
    schema_version: 1,
    source_model: { name: "fixture", version: "1", model_file: "fixture.xml", commit: "d".repeat(40), sha256: await sha256Bytes(modelBytes) },
    source_reference_pose: "first_exported_keyframe_requires_review",
    source_reference_pose_details: { sha256: await sha256Bytes(referencePoseBytes) },
    target_rig: {
      joint_count: 127,
      joints: target.joints.map((joint, index) => ({
        index, name: joint.name, parent_index: joint.parentIndex,
        parent_name: joint.parentIndex === -1 ? null : target.joints[joint.parentIndex].name,
        position: joint.position, quaternion: joint.quaternion, scale: joint.scale
      }))
    },
    source_body_inventory: sourceBodies,
    mappings,
    explicitly_unmapped_bodies: []
  });
}
async function base(names: string[], requiredTargetJointNames = ["mhr_1", "mhr_2"]) {
  const mappingReviewDocumentJson = await reviewDocument(names);
  return {
    action: "WALK" as const,
    sourceModelBytes: modelBytes,
    sourceReferencePoseBytes: referencePoseBytes,
    mappingDocumentSha256: await (await import("./mhr-retarget-authorization")).sha256Utf8(mappingReviewDocumentJson),
    targetRestRig: rig(),
    mappingReviewDocumentJson,
    requiredTargetJointNames
  };
}

describe("MHR retarget authorization", () => {
  it("fingerprints the complete target rig deterministically", async () => {
    expect(await fingerprintMhrTargetRigSha256(rig()))
      .toBe(await fingerprintMhrTargetRigSha256(rig()));
  });

  it("keeps structurally ready but incomplete mappings at mapping_ready", async () => {
    const result = await createMhrRetargetAuthorization(await base(["mhr_1"]));
    expect(result.authorization.status).toBe("mapping_ready");
    expect(result.missingRequiredTargetJointNames).toEqual(["mhr_2"]);
  });

  it("requires all action-specific target joints before action_ready", async () => {
    const result = await createMhrRetargetAuthorization(await base(["mhr_1", "mhr_2"]));
    expect(result.authorization.status).toBe("action_ready");
    expect(result.missingRequiredTargetJointNames).toEqual([]);
  });

  it("does not treat a reviewer name or ready audit as an approval signature", async () => {
    const input = await base(["mhr_1", "mhr_2"]);
    const result = await createMhrRetargetAuthorization(input);
    expect(result.authorization.status).toBe("action_ready");
    await expect(validateMhrRetargetAuthorization(
      result.authorization,
      {
        action: "WALK",
        sourceModelBytes: modelBytes,
        sourceReferencePoseBytes: referencePoseBytes,
        mappingDocumentSha256: input.mappingDocumentSha256,
        mappingReviewDocumentJson: input.mappingReviewDocumentJson,
        targetRestRig: rig(),
        requiredTargetJointNames: ["mhr_1", "mhr_2"]
      },
      async () => true
    )).rejects.toThrow(/approved/);
  });

  it("requires an externally verifiable signed approval", async () => {
    const input = await base(["mhr_1", "mhr_2"]);
    const result = await createMhrRetargetAuthorization({
      ...input,
      reviewerAttestation: { reviewerRecordId: "review-001", signature: "signed-payload" }
    });
    expect(result.authorization.status).toBe("approved");
    const current = {
      action: "WALK" as const,
      sourceModelBytes: modelBytes,
      sourceReferencePoseBytes: referencePoseBytes,
      mappingDocumentSha256: input.mappingDocumentSha256,
      mappingReviewDocumentJson: input.mappingReviewDocumentJson,
      targetRestRig: rig(),
      requiredTargetJointNames: input.requiredTargetJointNames
    };
    await expect(validateMhrRetargetAuthorization(
      result.authorization, current, async input => input.reviewerRecordId === "review-001"
    )).resolves.toBeUndefined();
    await expect(validateMhrRetargetAuthorization(
      result.authorization, current, async () => false
    )).rejects.toThrow(/签名验证失败/);
  });

  it("rejects a changed mapping document even when the caller reuses the approved digest", async () => {
    const input = await base(["mhr_1", "mhr_2"]);
    const result = await createMhrRetargetAuthorization({
      ...input,
      reviewerAttestation: { reviewerRecordId: "review-003", signature: "signature" }
    });
    const tamperedDocument = input.mappingReviewDocumentJson.replace(
      '"translationScale":1',
      '"translationScale":1.25'
    );
    expect(tamperedDocument).not.toBe(input.mappingReviewDocumentJson);
    await expect(validateMhrRetargetAuthorization(
      result.authorization,
      {
        action: "WALK",
        sourceModelBytes: modelBytes,
        sourceReferencePoseBytes: referencePoseBytes,
        mappingDocumentSha256: input.mappingDocumentSha256,
        mappingReviewDocumentJson: tamperedDocument,
        targetRestRig: rig(),
        requiredTargetJointNames: input.requiredTargetJointNames
      },
      async () => true
    )).rejects.toThrow(/哈希或重新计算的审核状态不合格/);
  });

  it("invalidates authorization when the target rig changes", async () => {
    const input = await base(["mhr_1", "mhr_2"]);
    const result = await createMhrRetargetAuthorization({
      ...input,
      reviewerAttestation: { reviewerRecordId: "review-002", signature: "signature" }
    });
    const changedRig = rig();
    changedRig.joints[20].position[1] += 0.001;
    await expect(validateMhrRetargetAuthorization(
      result.authorization,
      {
        action: "WALK",
        sourceModelBytes: modelBytes,
        sourceReferencePoseBytes: referencePoseBytes,
        mappingDocumentSha256: input.mappingDocumentSha256,
        mappingReviewDocumentJson: input.mappingReviewDocumentJson,
        targetRestRig: changedRig,
        requiredTargetJointNames: input.requiredTargetJointNames
      },
      async () => true
    )).rejects.toThrow(/不匹配/);
  });

  it("rejects malformed asset hashes and forged or incomplete review documents", async () => {
    await expect(createMhrRetargetAuthorization({
      ...await base(["mhr_1", "mhr_2"]), sourceModelBytes: new Uint8Array()
    })).rejects.toThrow(/原始字节/);
    await expect(createMhrRetargetAuthorization({
      ...await base(["mhr_1", "mhr_2"]),
      mappingReviewDocumentJson: "{}"
    })).rejects.toThrow(/JSON/);
  });
});
