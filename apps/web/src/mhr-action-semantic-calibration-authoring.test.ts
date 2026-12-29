import { describe, expect, it } from "vitest";
import { createMhrActionSemanticProfileFromReference } from "./mhr-action-semantic-calibration-authoring";
import type { MhrSkeletonMotionSample } from "./mhr-skeleton-motion-analysis";

function samples(position = 1): MhrSkeletonMotionSample[] {
  const make = (x: number) => ({
    space: "global" as const, coordinate_units: "meters" as const, quaternion_order: "xyzw" as const,
    scale_semantics: "uniform_multiplicative" as const, joint_count: 127,
    joints: Array.from({ length: 127 }, (_, index) => ({
      index, name: "joint_" + index, parent_index: index === 0 ? -1 : 0,
      global_position_m: [index === 1 ? x : 0, 0, 0] as [number, number, number],
      global_rotation_xyzw: [0, 0, 0, 1] as [number, number, number, number], global_scale: 1
    }))
  });
  return [
    { timeMs: 0, skeleton: make(0) },
    { timeMs: 1000, skeleton: make(position) }
  ];
}
const draft = (min = 0.9, max = 1.1) => ({
  action: "WAVE" as const, modelFamily: "mhr-v1.2.2", referenceClipId: "clip-wave-01",
  reviewer: "reviewer-1", notes: "已人工检查参考动作片段与关节映射。",
  features: [{
    id: "arm-relative-excursion", kind: "relative_joint_axis_excursion_m",
    joint: "joint_1", referenceJoint: "joint_0", axis: "x", expectedMin: min, expectedMax: max
  }]
});

describe("MHR semantic calibration authoring", () => {
  it("binds a manually reviewed envelope to the observed runtime rig and reference clip", () => {
    const result = createMhrActionSemanticProfileFromReference(draft(), samples(), {
      reviewedAt: "2026-12-30T12:00:00.000Z"
    });
    expect(result.profile.rigTopologyFingerprint).toMatch(/^[0-9a-f]{8}$/);
    expect(result.profile.calibration.referenceClipId).toBe("clip-wave-01");
    expect(result.profile.calibration.reviewer).toBe("reviewer-1");
    expect(result.validation.status).toBe("within_calibrated_envelope");
    expect(result.validation.featureResults[0].observed).toBe(1);
  });

  it("rejects decimated, insufficient, and out-of-envelope reference playback", () => {
    expect(() => createMhrActionSemanticProfileFromReference(draft(), samples(), { samplesDecimated: true }))
      .toThrow(/Decimated/);
    expect(() => createMhrActionSemanticProfileFromReference(draft(), [samples()[0]]))
      .toThrow(/At least two/);
    expect(() => createMhrActionSemanticProfileFromReference(draft(2, 3), samples()))
      .toThrow(/does not fit/);
  });

  it("rejects features that reference joints absent from the real rig", () => {
    const invalid = draft();
    invalid.features[0].joint = "guessed_joint";
    expect(() => createMhrActionSemanticProfileFromReference(invalid, samples()))
      .toThrow(/unknown rig joint/);
  });

  it("requires human review metadata and a valid reference timestamp", () => {
    expect(() => createMhrActionSemanticProfileFromReference({ ...draft(), reviewer: " " }, samples()))
      .toThrow(/reviewer/);
    expect(() => createMhrActionSemanticProfileFromReference(draft(), samples(), { reviewedAt: "not-a-date" }))
      .toThrow(/metadata/);
  });
});
