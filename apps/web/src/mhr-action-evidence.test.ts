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

describe("MHR action pose evidence", () => {
  it("records the final skeleton response but explicitly leaves pose verification unverified", () => {
    const evidence = createMhrActionPoseEvidence(skeleton, 2000, "2026-12-26T00:00:00.000Z");
    expect(evidence.verification).toBe("unverified");
    expect(evidence.jointCount).toBe(2);
    expect(evidence.rootJoint.positionMeters).toEqual([0, 1, 0]);
    expect(describeMhrActionPoseEvidence(evidence)).toContain("Pose verification: unverified.");
    expect(describeMhrActionPoseEvidence(evidence)).toContain("No action-specific target skeleton");
  });

  it("rejects malformed skeleton and timestamp evidence", () => {
    expect(() => createMhrActionPoseEvidence({ ...skeleton, joint_count: 3 }, 2000)).toThrow(/malformed/);
    expect(() => createMhrActionPoseEvidence(skeleton, Number.NaN)).toThrow(/malformed/);
    expect(() => createMhrActionPoseEvidence({ ...skeleton, joints: skeleton.joints.map((joint) => ({ ...joint, parent_index: -1 })) }, 2000)).toThrow(/exactly one root/);
  });
});
