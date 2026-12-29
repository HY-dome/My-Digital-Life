import { describe, expect, it } from "vitest";
import { analyzeMhrSkeletonMotion } from "./mhr-skeleton-motion-analysis";
import type { MhrGlobalSkeleton } from "./mhr-skeleton-transforms";

function skeleton(x: number, angle: number, negate = false): MhrGlobalSkeleton {
  let q: [number, number, number, number] = [0, 0, Math.sin(angle / 2), Math.cos(angle / 2)];
  if (negate) q = q.map((value) => -value) as typeof q;
  return {
    space: "global", coordinate_units: "meters", quaternion_order: "xyzw",
    scale_semantics: "uniform_multiplicative", joint_count: 127,
    joints: Array.from({ length: 127 }, (_, index) => ({
      index, name: "joint_" + index, parent_index: index === 0 ? -1 : 0,
      global_position_m: [x, 0, 0] as [number, number, number],
      global_rotation_xyzw: q, global_scale: 1
    }))
  };
}

function skeletonWithQuaternion(x: number, q: [number, number, number, number]): MhrGlobalSkeleton {
  const value = skeleton(x, 0);
  value.joints.forEach((joint) => { joint.global_rotation_xyzw = [...q]; });
  return value;
}

describe("MHR observed global skeleton motion analysis", () => {
  it("uses uneven timestamps and shortest quaternion rotation", () => {
    const report = analyzeMhrSkeletonMotion([
      { timeMs: 0, skeleton: skeleton(0, 0) },
      { timeMs: 500, skeleton: skeleton(0.5, Math.PI / 4) },
      { timeMs: 2000, skeleton: skeleton(2, Math.PI / 2, true) }
    ]);
    const root = report.perJoint[0];
    expect(report.sampleCount).toBe(3);
    expect(report.jointCount).toBe(127);
    expect(report.sampledDurationMs).toBe(2000);
    expect(report.samplesDecimated).toBe(false);
    expect(root.translation.velocityMPerSecond.max).toBeCloseTo(1);
    expect(root.translation.accelerationMPerSecond2.max).toBeCloseTo(0);
    expect(root.rotation.angularVelocityRadPerSecond.max).toBeCloseTo(Math.PI / 2);
    expect(root.rotation.quaternionSignEquivalentTransitions).toBe(1);
  });

  it("keeps finite RMS and vector magnitudes for large but finite trajectories", () => {
    const report = analyzeMhrSkeletonMotion([
      { timeMs: 0, skeleton: skeleton(0, 0) },
      { timeMs: 1000, skeleton: skeleton(1e38, 0) },
      { timeMs: 2000, skeleton: skeleton(2e38, 0) }
    ]);
    const root = report.perJoint[0];
    expect(Number.isFinite(root.translation.velocityMPerSecond.rms)).toBe(true);
    expect(root.translation.velocityMPerSecond.rms! / 1e38).toBeCloseTo(1, 12);
    expect(root.translation.velocityMPerSecond.max! / 1e38).toBeCloseTo(1, 12);
  });
  it("records when the caller has decimated long-action observations", () => {
    const report = analyzeMhrSkeletonMotion([
      { timeMs: 0, skeleton: skeleton(0, 0) },
      { timeMs: 1000, skeleton: skeleton(1, 0) }
    ], { samplesDecimated: true });
    expect(report.samplesDecimated).toBe(true);
    expect(report.limitations.some((item) => item.includes("decimated"))).toBe(true);
  });
  it("detects angular acceleration when the rotation axis changes at constant angular speed", () => {
    const half = Math.sqrt(0.5);
    const report = analyzeMhrSkeletonMotion([
      { timeMs: 0, skeleton: skeletonWithQuaternion(0, [0, 0, 0, 1]) },
      { timeMs: 1000, skeleton: skeletonWithQuaternion(0, [0, 0, half, half]) },
      { timeMs: 2000, skeleton: skeletonWithQuaternion(0, [0.5, -0.5, 0.5, 0.5]) }
    ]);
    const rotation = report.perJoint[0].rotation;
    expect(rotation.angularVelocityRadPerSecond.max).toBeCloseTo(Math.PI / 2);
    expect(rotation.angularAccelerationRadPerSecond2.max).toBeGreaterThan(2.2);
  });
  it("rejects duplicate timestamps and changing rig hierarchies", () => {
    const first = skeleton(0, 0), second = skeleton(1, 0);
    expect(() => analyzeMhrSkeletonMotion([
      { timeMs: 0, skeleton: first }, { timeMs: 0, skeleton: second }
    ])).toThrow(/strictly increasing/);
    second.joints[8].parent_index = 7;
    expect(() => analyzeMhrSkeletonMotion([
      { timeMs: 0, skeleton: first }, { timeMs: 1000, skeleton: second }
    ])).toThrow(/changed the rig joint order or hierarchy/);
  });

  it("requires complete 127-joint runtime observations", () => {
    const incomplete = skeleton(0, 0);
    incomplete.joints.pop(); incomplete.joint_count = 126;
    expect(() => analyzeMhrSkeletonMotion([
      { timeMs: 0, skeleton: incomplete }, { timeMs: 1000, skeleton: skeleton(1, 0) }
    ])).toThrow();
  });
});

  it("marks acceleration and jerk unavailable instead of reporting false zero values", () => {
    const report = analyzeMhrSkeletonMotion([
      { timeMs: 0, skeleton: skeleton(0, 0) },
      { timeMs: 1000, skeleton: skeleton(1, 0) }
    ]);
    const translation = report.perJoint[0].translation;
    expect(translation.velocityMPerSecond.max).toBe(1);
    expect(translation.accelerationMPerSecond2.available).toBe(false);
    expect(translation.accelerationMPerSecond2.max).toBeNull();
    expect(translation.jerkMPerSecond3.available).toBe(false);
    expect(report.peaks.translationAccelerationMPerSecond2.available).toBe(false);
    expect(report.warnings.some((warning) => warning.includes("至少需要 3 帧"))).toBe(true);
  });

  it("reports peak time and the maximum observed sampling gap", () => {
    const report = analyzeMhrSkeletonMotion([
      { timeMs: 0, skeleton: skeleton(0, 0) },
      { timeMs: 500, skeleton: skeleton(0.5, 0) },
      { timeMs: 2000, skeleton: skeleton(3.5, 0) },
      { timeMs: 3000, skeleton: skeleton(4.5, 0) }
    ]);
    const peak = report.peaks.translationVelocityMPerSecond;
    expect(peak.available).toBe(true);
    expect(peak.peakTimeMs).toBe(1250);
    expect(peak.peakSampleIndex).toBe(1);
    expect(report.samplingQuality.maxIntervalMs).toBe(1500);
    expect(report.samplingQuality.maxGapStartMs).toBe(500);
    expect(report.samplingQuality.maxGapEndMs).toBe(2000);
    expect(report.perJoint[0].translation.jerkMPerSecond3.available).toBe(true);
  });

  it("rejects finite input trajectories whose finite differences overflow", () => {
    expect(() => analyzeMhrSkeletonMotion([
      { timeMs: 0, skeleton: skeleton(0, 0) },
      { timeMs: 1e-300, skeleton: skeleton(1e38, 0) }
    ])).toThrow(/derivative overflowed/);
  });


describe("MHR root-relative translation analysis", () => {
  it("removes whole-body translation while retaining limb movement relative to the root", () => {
    const samples = [
      { timeMs: 0, skeleton: skeleton(0, 0) },
      { timeMs: 1000, skeleton: skeleton(10, 0) },
      { timeMs: 2000, skeleton: skeleton(20, 0) }
    ];
    samples[0].skeleton.joints[1].global_position_m = [0, 0, 0];
    samples[1].skeleton.joints[1].global_position_m = [11, 0, 0];
    samples[2].skeleton.joints[1].global_position_m = [20, 0, 0];
    const report = analyzeMhrSkeletonMotion(samples);
    expect(report.rootJointIndex).toBe(0);
    expect(report.perJoint[1].translation.velocityMPerSecond.max).toBe(11);
    expect(report.perJoint[1].rootRelativeTranslation.velocityMPerSecond.max).toBe(1);
    expect(report.perJoint[1].rootRelativeTranslation.accelerationMPerSecond2.max).toBe(2);
    expect(report.peaks.rootRelativeVelocityMPerSecond.jointName).toBe("joint_1");
  });

  it("removes root rotation and uniform scale from root-frame limb coordinates", () => {
    const samples = [
      { timeMs: 0, skeleton: skeleton(0, 0) },
      { timeMs: 1000, skeleton: skeleton(10, Math.PI / 2) }
    ];
    for (const sample of samples) {
      sample.skeleton.joints[0].global_scale = 2;
      sample.skeleton.joints[1].global_scale = 2;
    }
    samples[0].skeleton.joints[1].global_position_m = [2, 0, 0];
    samples[1].skeleton.joints[1].global_position_m = [10, 2, 0];
    const report = analyzeMhrSkeletonMotion(samples);
    expect(report.perJoint[1].rootRelativeTranslation.velocityMPerSecond.max).toBeCloseTo(0);
    expect(report.peaks.rootRelativeVelocityMPerSecond.value).toBeCloseTo(0);
  });
});


describe("MHR root-relative rotation analysis", () => {
  it("removes whole-body rotation when all joints follow the root orientation", () => {
    const samples = [
      { timeMs: 0, skeleton: skeletonWithQuaternion(0, [0, 0, 0, 1]) },
      { timeMs: 1000, skeleton: skeletonWithQuaternion(0, [0, 0, Math.sin(Math.PI / 8), Math.cos(Math.PI / 8)]) },
      { timeMs: 2000, skeleton: skeletonWithQuaternion(0, [0, 0, Math.sin(Math.PI / 4), Math.cos(Math.PI / 4)]) }
    ];
    const report = analyzeMhrSkeletonMotion(samples);
    expect(report.perJoint[1].rootRelativeRotation.angularVelocityRadPerSecond.max).toBeCloseTo(0);
    expect(report.perJoint[1].rootRelativeRotation.angularAccelerationRadPerSecond2.max).toBeCloseTo(0);
    expect(report.peaks.rootRelativeAngularVelocityRadPerSecond.value).toBeCloseTo(0);
  });

  it("detects rotation of a joint relative to a stationary root", () => {
    const samples = [
      { timeMs: 0, skeleton: skeletonWithQuaternion(0, [0, 0, 0, 1]) },
      { timeMs: 1000, skeleton: skeletonWithQuaternion(0, [0, 0, 0, 1]) },
      { timeMs: 2000, skeleton: skeletonWithQuaternion(0, [0, 0, 0, 1]) }
    ];
    samples[1].skeleton.joints[1].global_rotation_xyzw = [0, 0, Math.sin(Math.PI / 8), Math.cos(Math.PI / 8)];
    samples[2].skeleton.joints[1].global_rotation_xyzw = [0, 0, Math.sin(Math.PI / 4), Math.cos(Math.PI / 4)];
    const report = analyzeMhrSkeletonMotion(samples);
    expect(report.perJoint[1].rootRelativeRotation.angularVelocityRadPerSecond.max).toBeCloseTo(Math.PI / 4);
    expect(report.peaks.rootRelativeAngularVelocityRadPerSecond.jointName).toBe("joint_1");
  });

  it("handles quaternion sign-equivalent root-relative rotations", () => {
    const samples = [
      { timeMs: 0, skeleton: skeletonWithQuaternion(0, [0, 0, 0, 1]) },
      { timeMs: 1000, skeleton: skeletonWithQuaternion(0, [0, 0, Math.sin(Math.PI / 8), Math.cos(Math.PI / 8)]) },
      { timeMs: 2000, skeleton: skeletonWithQuaternion(0, [0, 0, Math.sin(Math.PI / 4), Math.cos(Math.PI / 4)]) }
    ];
    samples[2].skeleton.joints.forEach((joint) => {
      joint.global_rotation_xyzw = joint.global_rotation_xyzw.map((value) => -value) as [number, number, number, number];
    });
    const report = analyzeMhrSkeletonMotion(samples);
    expect(report.perJoint[1].rootRelativeRotation.angularVelocityRadPerSecond.max).toBeCloseTo(0);
    expect(report.perJoint[1].rootRelativeRotation.quaternionSignEquivalentTransitions).toBe(0);
  });
});
