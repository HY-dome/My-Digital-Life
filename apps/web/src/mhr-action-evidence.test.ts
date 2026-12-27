import { describe, expect, it } from "vitest";
import { createMhrActionPoseEvidence, describeMhrActionPoseEvidence } from "./mhr-action-evidence";
import type { MhrGlobalSkeleton } from "./mhr-skeleton-transforms";

const skeleton: MhrGlobalSkeleton = {
  space: "global", coordinate_units: "meters", quaternion_order: "xyzw",
  scale_semantics: "uniform_multiplicative", joint_count: 2,
  joints: [
    { index: 0, name: "root", parent_index: -1, global_position_m: [0, 1, 0], global_rotation_xyzw: [0, 0, 0, 1], global_scale: 1 },
    { index: 1, name: "spine", parent_index: 0, global_position_m: [0, 1.2, 0], global_rotation_xyzw: [0, 0, 0, 1], global_scale: 1 }
  ]
};
const target = Array.from({ length: 204 }, (_, index) => index === 12 ? 0.25 : 0);

describe("MHR action pose evidence", () => {
  it("correlates requested pose parameters with returned skeleton but keeps verification unverified", () => {
    const evidence = createMhrActionPoseEvidence("WALK", "walk-clip", target, skeleton, 2000, "2026-12-26T00:00:00.000Z");
    expect(evidence.verification).toBe("unverified");
    expect(evidence.action).toBe("WALK");
    expect(evidence.clipId).toBe("walk-clip");
    expect(evidence.targetPoseParameters.count).toBe(204);
    expect(evidence.targetPoseParameters.nonZeroCount).toBe(1);
    expect(evidence.targetPoseParameters.fingerprint).toMatch(/^[0-9a-f]{8}$/);
    expect(evidence.returnedSkeleton.jointCount).toBe(2);
    expect(evidence.returnedSkeleton.rootJoint.positionMeters).toEqual([0, 1, 0]);
    expect(describeMhrActionPoseEvidence(evidence)).toContain("calibration and action-specific tolerances are not configured");
  });

  it("produces stable fingerprints for identical inputs", () => {
    const first = createMhrActionPoseEvidence("SIT", "sit-clip", target, skeleton, 1000, "2026-12-26T00:00:00.000Z");
    const second = createMhrActionPoseEvidence("SIT", "sit-clip", [...target], skeleton, 1000, "2026-12-26T00:00:00.000Z");
    expect(first.targetPoseParameters.fingerprint).toBe(second.targetPoseParameters.fingerprint);
    expect(first.returnedSkeleton.topologyFingerprint).toBe(second.returnedSkeleton.topologyFingerprint);
  });

  it("rejects malformed target vectors, skeletons, and timestamps", () => {
    expect(() => createMhrActionPoseEvidence("WALK", "clip", target.slice(1), skeleton, 2000)).toThrow(/malformed/);
    expect(() => createMhrActionPoseEvidence("WALK", "clip", target.map((v, i) => i === 0 ? Number.NaN : v), skeleton, 2000)).toThrow(/malformed/);
    expect(() => createMhrActionPoseEvidence("WALK", "clip", target, { ...skeleton, joint_count: 3 }, 2000)).toThrow();
    expect(() => createMhrActionPoseEvidence("WALK", "clip", target, skeleton, Number.NaN)).toThrow(/malformed/);
  });
});
