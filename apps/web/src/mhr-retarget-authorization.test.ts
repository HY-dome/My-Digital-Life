import { describe, expect, it } from "vitest";
import type { MhrBodyPoseMappingAudit } from "./mhr-body-pose-mapping-audit";
import type { RigSkeleton } from "./rig-retargeter";
import {
  createMhrRetargetAuthorization,
  fingerprintMhrTargetRigSha256,
  validateMhrRetargetAuthorization
} from "./mhr-retarget-authorization";

const digest = "a".repeat(64);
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
function audit(names: string[]): MhrBodyPoseMappingAudit {
  return {
    status: "ready",
    sourceBodyCount: names.length,
    targetJointCount: 127,
    mappingCount: names.length,
    verifiedMappingCount: names.length,
    explicitlyUnmappedBodyCount: 0,
    mappings: names.map((name, index) => ({
      sourceBodyName: `source_${index}`,
      sourceParentBodyName: index === 0 ? "" : `source_${index - 1}`,
      targetMhrJointName: name,
      targetParentMhrJointName: index === 0 ? null : names[index - 1],
      sourceParentToTargetParentBasis: [0, 0, 0, 1] as [number, number, number, number],
      sourceJointToTargetJointBasis: [0, 0, 0, 1] as [number, number, number, number],
      translationScale: 1,
      allowTranslation: false,
      evidence: {
        sourceName: "fixture", sourceVersion: "1", sourceLocator: "fixture://source",
        method: "test", reviewedAt: "2026-12-30T00:00:00.000Z",
        reviewer: "test", status: "verified" as const
      },
      validationStatus: "passed" as const
    })),
    unmappedBodies: [],
    issues: [],
    execution: "not_executed"
  };
}
const base = (names: string[]) => ({
  action: "WALK" as const,
  sourceModelSha256: digest,
  sourceReferencePoseSha256: "b".repeat(64),
  mappingDocumentSha256: "c".repeat(64),
  targetRestRig: rig(),
  mappingAudit: audit(names),
  requiredTargetJointNames: ["mhr_0", "mhr_1"]
});

describe("MHR retarget authorization", () => {
  it("fingerprints the complete target rig deterministically", async () => {
    expect(await fingerprintMhrTargetRigSha256(rig()))
      .toBe(await fingerprintMhrTargetRigSha256(rig()));
  });

  it("keeps structurally ready but incomplete mappings at mapping_ready", async () => {
    const result = await createMhrRetargetAuthorization(base(["mhr_0"]));
    expect(result.authorization.status).toBe("mapping_ready");
    expect(result.missingRequiredTargetJointNames).toEqual(["mhr_1"]);
  });

  it("requires all action-specific target joints before action_ready", async () => {
    const result = await createMhrRetargetAuthorization(base(["mhr_0", "mhr_1"]));
    expect(result.authorization.status).toBe("action_ready");
    expect(result.missingRequiredTargetJointNames).toEqual([]);
  });

  it("does not treat a reviewer name or ready audit as an approval signature", async () => {
    const result = await createMhrRetargetAuthorization(base(["mhr_0", "mhr_1"]));
    expect(result.authorization.status).toBe("action_ready");
    await expect(validateMhrRetargetAuthorization(
      result.authorization,
      {
        action: "WALK",
        sourceModelSha256: digest,
        sourceReferencePoseSha256: "b".repeat(64),
        mappingDocumentSha256: "c".repeat(64),
        targetRestRig: rig(),
        requiredTargetJointNames: ["mhr_0", "mhr_1"]
      },
      async () => true
    )).rejects.toThrow(/approved/);
  });

  it("requires an externally verifiable signed approval", async () => {
    const result = await createMhrRetargetAuthorization({
      ...base(["mhr_0", "mhr_1"]),
      reviewerAttestation: { reviewerRecordId: "review-001", signature: "signed-payload" }
    });
    expect(result.authorization.status).toBe("approved");
    const current = {
      action: "WALK" as const,
      sourceModelSha256: digest,
      sourceReferencePoseSha256: "b".repeat(64),
      mappingDocumentSha256: "c".repeat(64),
      targetRestRig: rig(),
      requiredTargetJointNames: ["mhr_0", "mhr_1"]
    };
    await expect(validateMhrRetargetAuthorization(
      result.authorization, current, async input => input.reviewerRecordId === "review-001"
    )).resolves.toBeUndefined();
    await expect(validateMhrRetargetAuthorization(
      result.authorization, current, async () => false
    )).rejects.toThrow(/签名验证失败/);
  });

  it("invalidates authorization when the target rig changes", async () => {
    const result = await createMhrRetargetAuthorization({
      ...base(["mhr_0", "mhr_1"]),
      reviewerAttestation: { reviewerRecordId: "review-002", signature: "signature" }
    });
    const changedRig = rig();
    changedRig.joints[20].position[1] += 0.001;
    await expect(validateMhrRetargetAuthorization(
      result.authorization,
      {
        action: "WALK",
        sourceModelSha256: digest,
        sourceReferencePoseSha256: "b".repeat(64),
        mappingDocumentSha256: "c".repeat(64),
        targetRestRig: changedRig,
        requiredTargetJointNames: ["mhr_0", "mhr_1"]
      },
      async () => true
    )).rejects.toThrow(/不匹配/);
  });

  it("rejects malformed asset hashes and incomplete mapping audits", async () => {
    await expect(createMhrRetargetAuthorization({
      ...base(["mhr_0", "mhr_1"]), sourceModelSha256: "not-a-hash"
    })).rejects.toThrow(/SHA-256/);
    await expect(createMhrRetargetAuthorization({
      ...base(["mhr_0", "mhr_1"]),
      mappingAudit: { ...audit(["mhr_0", "mhr_1"]), status: "incomplete" }
    })).rejects.toThrow(/ready/);
  });
});
