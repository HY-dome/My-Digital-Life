import { describe, expect, it } from "vitest";
import {
  analyzeMhrActionSemanticProfile, fingerprintMhrRigTopology,
  validateMhrActionSemanticProfile, type MhrActionSemanticProfile
} from "./mhr-action-semantic-validation";
import type { MhrGlobalSkeleton } from "./mhr-skeleton-transforms";
function withRotations(base: MhrGlobalSkeleton, rootRotation: [number, number, number, number],
  jointRotation: [number, number, number, number]): MhrGlobalSkeleton {
  return { ...base, joints: base.joints.map((joint) => ({
    ...joint,
    global_rotation_xyzw: joint.index === 0 ? rootRotation : joint.index === 5 ? jointRotation : joint.global_rotation_xyzw
  })) };
}
function skeleton(offset: number, rootOffset = 0, offsetY = 0, offsetZ = 0): MhrGlobalSkeleton {
  return {
    space: "global", coordinate_units: "meters", quaternion_order: "xyzw",
    scale_semantics: "uniform_multiplicative", joint_count: 127,
    joints: Array.from({ length: 127 }, (_, index) => ({
      index, name: "joint_" + index, parent_index: index === 0 ? -1 : 0,
      global_position_m: [
        rootOffset + (index === 5 ? offset : 0),
        (index === 6 ? 1 : 0) + (index === 5 ? offsetY : 0),
        index === 5 ? offsetZ : 0
      ] as [number, number, number],
      global_rotation_xyzw: [0, 0, 0, 1], global_scale: 1
    }))
  };
}
const first = skeleton(0);
const profile: MhrActionSemanticProfile = {
  version: 1, action: "WAVE", modelFamily: "fixture-model",
  rigTopologyFingerprint: fingerprintMhrRigTopology(first),
  calibration: { referenceClipId: "reviewed-reference-wave-01", reviewer: "fixture-reviewer",
    reviewedAt: "2026-12-29T00:00:00.000Z", notes: "Synthetic profile for validator tests only." },
  features: [
    { id: "landmark-excursion", kind: "joint_axis_excursion_m", joint: "joint_5", axis: "x", expectedMin: 10.9, expectedMax: 11.1 },
    { id: "root-relative-excursion", kind: "relative_joint_axis_excursion_m", joint: "joint_5", referenceJoint: "joint_0", axis: "x", expectedMin: 0.9, expectedMax: 1.1 },
    { id: "root-relative-path", kind: "relative_joint_axis_path_length_m", joint: "joint_5", referenceJoint: "joint_0", axis: "x", expectedMin: 0.9, expectedMax: 1.1 },
    { id: "relative-position", kind: "relative_joint_axis_mean_m", joint: "joint_6", referenceJoint: "joint_0", axis: "y", expectedMin: 0.9, expectedMax: 1.1 },
    { id: "pair-distance", kind: "joint_pair_distance_mean_m", jointA: "joint_0", jointB: "joint_6", expectedMin: 0.9, expectedMax: 1.1 },
    { id: "relative-rotation", kind: "relative_joint_rotation_excursion_rad", joint: "joint_5", referenceJoint: "joint_0", expectedMin: 0, expectedMax: 1 }
  ]
};
describe("MHR calibrated action semantic profile", () => {
  it("measures configured runtime landmarks against calibrated envelopes", () => {
    const report = analyzeMhrActionSemanticProfile(profile, "WAVE", "fixture-model", [
      { timeMs: 0, skeleton: skeleton(0) }, { timeMs: 1000, skeleton: skeleton(1, 10) }
    ]);
    expect(report.status).toBe("within_calibrated_envelope");
    expect(report.featureResults.map((item) => item.passed)).toEqual([true, true, true, true, true, true]);
  });
  it("measures direct parent-child local translation excursion and rejects a non-parent reference", () => {
    const parentChildProfile: MhrActionSemanticProfile = {
      ...profile,
      features: [{ id: "elbow-local-offset", kind: "parent_child_local_translation_excursion_m",
        joint: "joint_5", parentJoint: "joint_0", expectedMin: 0.9, expectedMax: 1.1 }]
    };
    const report = analyzeMhrActionSemanticProfile(parentChildProfile, "WAVE", "fixture-model", [
      { timeMs: 0, skeleton: skeleton(0, 0) },
      { timeMs: 1000, skeleton: skeleton(1, 10) }
    ]);
    expect(report.status).toBe("within_calibrated_envelope");
    expect(report.featureResults[0].observed).toBeCloseTo(1, 8);
    expect(report.featureResults[0].unit).toBe("meters");

    const invalidParentProfile: MhrActionSemanticProfile = {
      ...parentChildProfile,
      features: [{ id: "invalid-parent", kind: "parent_child_local_translation_excursion_m",
        joint: "joint_5", parentJoint: "joint_6", expectedMin: 0, expectedMax: 1 }]
    };
    const mismatch = analyzeMhrActionSemanticProfile(invalidParentProfile, "WAVE", "fixture-model", [
      { timeMs: 0, skeleton: first }, { timeMs: 1000, skeleton: skeleton(1) }
    ]);
    expect(mismatch.status).toBe("rig_mismatch");
    expect(mismatch.featureResults).toEqual([]);
  });
  it("measures parent-child local rotation excursion and rejects a non-parent reference", () => {
    const identity: [number, number, number, number] = [0, 0, 0, 1];
    const root45: [number, number, number, number] = [0, 0, Math.sin(Math.PI / 8), Math.cos(Math.PI / 8)];
    const root90: [number, number, number, number] = [0, 0, Math.sin(Math.PI / 4), Math.cos(Math.PI / 4)];
    const joint90: [number, number, number, number] = [0, 0, Math.sin(Math.PI / 4), Math.cos(Math.PI / 4)];
    const joint180: [number, number, number, number] = [0, 0, 1, 0];
    const localRotationProfile: MhrActionSemanticProfile = {
      ...profile,
      features: [{ id: "elbow-local-rotation", kind: "parent_child_local_rotation_excursion_rad",
        joint: "joint_5", parentJoint: "joint_0", expectedMin: Math.PI / 2 - 0.001, expectedMax: Math.PI / 2 + 0.001 }]
    };
    const report = analyzeMhrActionSemanticProfile(localRotationProfile, "WAVE", "fixture-model", [
      { timeMs: 0, skeleton: withRotations(first, identity, identity) },
      { timeMs: 500, skeleton: withRotations(first, root45, joint90) },
      { timeMs: 1000, skeleton: withRotations(first, root90, joint180) }
    ]);
    expect(report.status).toBe("within_calibrated_envelope");
    expect(report.featureResults[0].observed).toBeCloseTo(Math.PI / 2, 8);
    expect(report.featureResults[0].unit).toBe("radians");

    const commonRotation = analyzeMhrActionSemanticProfile(localRotationProfile, "WAVE", "fixture-model", [
      { timeMs: 0, skeleton: withRotations(first, identity, identity) },
      { timeMs: 1000, skeleton: withRotations(first, root90, root90) }
    ]);
    expect(commonRotation.featureResults[0].observed).toBeCloseTo(0, 8);

    const invalidParentProfile: MhrActionSemanticProfile = {
      ...localRotationProfile,
      features: [{ id: "invalid-local-parent", kind: "parent_child_local_rotation_excursion_rad",
        joint: "joint_5", parentJoint: "joint_6", expectedMin: 0, expectedMax: Math.PI }]
    };
    const mismatch = analyzeMhrActionSemanticProfile(invalidParentProfile, "WAVE", "fixture-model", [
      { timeMs: 0, skeleton: first }, { timeMs: 1000, skeleton: withRotations(first, root90, joint180) }
    ]);
    expect(mismatch.status).toBe("rig_mismatch");
    expect(mismatch.featureResults).toEqual([]);
  });
  it("measures joint rotation relative to a reference joint and ignores common body rotation and quaternion sign", () => {
    const identity: [number, number, number, number] = [0, 0, 0, 1];
    const root45: [number, number, number, number] = [0, 0, Math.sin(Math.PI / 8), Math.cos(Math.PI / 8)];
    const joint90: [number, number, number, number] = [0, 0, Math.sin(Math.PI / 4), Math.cos(Math.PI / 4)];
    const negativeJoint90: [number, number, number, number] = joint90.map((value) => -value) as [number, number, number, number];
    const rotationProfile: MhrActionSemanticProfile = {
      ...profile,
      features: [{ id: "relative-rotation", kind: "relative_joint_rotation_excursion_rad",
        joint: "joint_5", referenceJoint: "joint_0", expectedMin: Math.PI / 4 - 0.001, expectedMax: Math.PI / 4 + 0.001 }]
    };
    const report = analyzeMhrActionSemanticProfile(rotationProfile, "WAVE", "fixture-model", [
      { timeMs: 0, skeleton: withRotations(first, identity, identity) },
      { timeMs: 500, skeleton: withRotations(first, root45, joint90) },
      { timeMs: 1000, skeleton: withRotations(first, root45, negativeJoint90) }
    ]);
    expect(report.featureResults[0].observed).toBeCloseTo(Math.PI / 4, 8);
    expect(report.featureResults[0].unit).toBe("radians");
    expect(report.status).toBe("within_calibrated_envelope");
    const scaledQuaternions = analyzeMhrActionSemanticProfile(rotationProfile, "WAVE", "fixture-model", [
      { timeMs: 0, skeleton: withRotations(first, identity.map((value) => value * 2) as [number, number, number, number], identity) },
      { timeMs: 1000, skeleton: withRotations(first,
        root45.map((value) => value * 2) as [number, number, number, number],
        joint90.map((value) => value * 3) as [number, number, number, number]) }
    ]);
    expect(scaledQuaternions.featureResults[0].observed).toBeCloseTo(Math.PI / 4, 8);
    const commonRotation = analyzeMhrActionSemanticProfile(rotationProfile, "WAVE", "fixture-model", [
      { timeMs: 0, skeleton: withRotations(first, identity, identity) },
      { timeMs: 1000, skeleton: withRotations(first, root45, root45) }
    ]);
    expect(commonRotation.featureResults[0].observed).toBeCloseTo(0, 8);
  });
  it("measures relative angular path length across reversals without counting common body rotation", () => {
    const identity: [number, number, number, number] = [0, 0, 0, 1];
    const root45: [number, number, number, number] = [0, 0, Math.sin(Math.PI / 8), Math.cos(Math.PI / 8)];
    const root90: [number, number, number, number] = [0, 0, Math.sin(Math.PI / 4), Math.cos(Math.PI / 4)];
    const joint90: [number, number, number, number] = root90;
    const profileWithPath: MhrActionSemanticProfile = {
      ...profile,
      features: [{ id: "relative-rotation-path", kind: "relative_joint_rotation_path_length_rad",
        joint: "joint_5", referenceJoint: "joint_0", expectedMin: Math.PI / 2 - 0.001, expectedMax: Math.PI / 2 + 0.001 }]
    };
    const report = analyzeMhrActionSemanticProfile(profileWithPath, "WAVE", "fixture-model", [
      { timeMs: 0, skeleton: withRotations(first, identity, identity) },
      { timeMs: 500, skeleton: withRotations(first, root45, joint90) },
      { timeMs: 1000, skeleton: withRotations(first, root90, root90.map((value) => -value) as [number, number, number, number]) }
    ]);
    expect(report.featureResults[0].observed).toBeCloseTo(Math.PI / 2, 8);
    expect(report.featureResults[0].unit).toBe("radians");
    expect(report.status).toBe("within_calibrated_envelope");
  });
  it("measures limb excursion relative to the root and ignores whole-body translation", () => {
    const report = analyzeMhrActionSemanticProfile(profile, "WAVE", "fixture-model", [
      { timeMs: 0, skeleton: skeleton(0, 0) },
      { timeMs: 1000, skeleton: skeleton(1, 10) }
    ]);
    const relative = report.featureResults.find((item) => item.id === "root-relative-excursion");
    expect(relative?.observed).toBeCloseTo(1, 8);
    expect(relative?.passed).toBe(true);
    expect(report.featureResults.find((item) => item.id === "landmark-excursion")?.observed).toBeCloseTo(11, 8);
  });
  it("measures root-relative path length across reversals without counting whole-body translation", () => {
    const report = analyzeMhrActionSemanticProfile(profile, "WAVE", "fixture-model", [
      { timeMs: 0, skeleton: skeleton(0, 0) },
      { timeMs: 500, skeleton: skeleton(1, 10) },
      { timeMs: 1000, skeleton: skeleton(0, 20) }
    ]);
    const path = report.featureResults.find((item) => item.id === "root-relative-path");
    expect(path?.observed).toBeCloseTo(2, 8);
    expect(path?.passed).toBe(false);
  });
  it("measures three-dimensional root-relative path length across diagonal reversals", () => {
    const threeDimensionalProfile: MhrActionSemanticProfile = {
      ...profile,
      features: [{
        id: "root-relative-3d-path", kind: "relative_joint_path_length_3d_m",
        joint: "joint_5", referenceJoint: "joint_0", expectedMin: 5.99, expectedMax: 6.01
      }]
    };
    const report = analyzeMhrActionSemanticProfile(threeDimensionalProfile, "WAVE", "fixture-model", [
      { timeMs: 0, skeleton: skeleton(0, 0, 0, 0) },
      { timeMs: 500, skeleton: skeleton(1, 10, 2, 2) },
      { timeMs: 1000, skeleton: skeleton(0, 20, 0, 0) }
    ]);
    expect(report.featureResults[0].observed).toBeCloseTo(6, 8);
    expect(report.featureResults[0].passed).toBe(true);
  });
  it("uses elapsed-time weighting for mean features when playback samples are irregular", () => {
    const timeWeightedProfile: MhrActionSemanticProfile = {
      ...profile,
      features: [
        { id: "relative-time-mean", kind: "relative_joint_axis_mean_m", joint: "joint_5", referenceJoint: "joint_0",
          axis: "x", expectedMin: 9.4, expectedMax: 9.6 },
        { id: "pair-distance-time-mean", kind: "joint_pair_distance_mean_m", jointA: "joint_5", jointB: "joint_0",
          expectedMin: 9.4, expectedMax: 9.6 }
      ]
    };
    const report = analyzeMhrActionSemanticProfile(timeWeightedProfile, "WAVE", "fixture-model", [
      { timeMs: 0, skeleton: skeleton(0) },
      { timeMs: 100, skeleton: skeleton(10) },
      { timeMs: 1000, skeleton: skeleton(10) }
    ]);
    expect(report.featureResults.map((item) => item.observed)).toEqual([9.5, 9.5]);
    expect(report.featureResults.every((item) => item.passed)).toBe(true);
  });
  it("rejects non-finite derived measurements and excessive sample counts", () => {
    const overflowProfile: MhrActionSemanticProfile = {
      ...profile,
      features: [{ id: "overflow", kind: "relative_joint_axis_mean_m", joint: "joint_5",
        referenceJoint: "joint_0", axis: "x", expectedMin: 0, expectedMax: 1 }]
    };
    expect(() => analyzeMhrActionSemanticProfile(overflowProfile, "WAVE", "fixture-model", [
      { timeMs: -1e308, skeleton: skeleton(0) },
      { timeMs: 1e308, skeleton: skeleton(1) }
    ])).toThrow(/finite positive duration/);
    const excessive = Array.from({ length: 4097 }, (_, index) => ({
      timeMs: index, skeleton: first
    }));
    expect(() => analyzeMhrActionSemanticProfile(profile, "WAVE", "fixture-model", excessive))
      .toThrow(/no more than 4096/);
  });
  it("does not issue semantic envelope results from decimated playback observations", () => {
    const report = analyzeMhrActionSemanticProfile(
      profile, "WAVE", "fixture-model",
      [{ timeMs: 0, skeleton: first }, { timeMs: 1000, skeleton: skeleton(1) }],
      { samplesDecimated: true }
    );
    expect(report.status).toBe("inconclusive_decimated_samples");
    expect(report.featureResults).toEqual([]);
    expect(report.detail).toMatch(/decimated/);
  });
  it("rejects a changed runtime rig topology", () => {
    const changed = skeleton(1); changed.joints[6].parent_index = 5;
    const report = analyzeMhrActionSemanticProfile(profile, "WAVE", "fixture-model", [
      { timeMs: 0, skeleton: first }, { timeMs: 1000, skeleton: changed }
    ]);
    expect(report.status).toBe("rig_mismatch");
  });
  it("validates calibration provenance and bounded feature definitions", () => {
    expect(() => validateMhrActionSemanticProfile({ ...profile, calibration: { ...profile.calibration, reviewer: "" } }, "WAVE", "fixture-model")).toThrow();
    expect(() => validateMhrActionSemanticProfile({
      ...profile, features: [{ ...profile.features[0], expectedMin: 2, expectedMax: 1 }]
    }, "WAVE", "fixture-model")).toThrow(/feature range/);
    expect(analyzeMhrActionSemanticProfile(undefined, "WAVE", "fixture-model", []).status).toBe("not_configured");
  });
});
