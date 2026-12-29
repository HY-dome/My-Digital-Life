import { validateMhrGlobalSkeleton, type MhrGlobalSkeleton } from "./mhr-skeleton-transforms";

export type MhrSkeletonMotionSample = { timeMs: number; skeleton: MhrGlobalSkeleton };
export type MhrMotionMagnitudeStats = { sampleCount: number; rms: number; max: number };
export type MhrSkeletonJointContinuity = {
  jointIndex: number; jointName: string;
  translation: {
    velocityMPerSecond: MhrMotionMagnitudeStats;
    accelerationMPerSecond2: MhrMotionMagnitudeStats;
    jerkMPerSecond3: MhrMotionMagnitudeStats;
  };
  rotation: {
    angularVelocityRadPerSecond: MhrMotionMagnitudeStats;
    angularAccelerationRadPerSecond2: MhrMotionMagnitudeStats;
    angularJerkRadPerSecond3: MhrMotionMagnitudeStats;
    quaternionSignEquivalentTransitions: number;
  };
};
export type MhrSkeletonMotionPeak = { jointIndex: number; jointName: string; value: number };
export type MhrSkeletonMotionAnalysis = {
  sampleCount: number; jointCount: 127; sampledDurationMs: number; samplesDecimated: boolean;
  timestampBasis: "playback-sample-time-ms";
  derivativeMethod: "finite-difference-at-observed-sample-times";
  perJoint: MhrSkeletonJointContinuity[];
  peaks: {
    translationVelocityMPerSecond: MhrSkeletonMotionPeak;
    translationAccelerationMPerSecond2: MhrSkeletonMotionPeak;
    translationJerkMPerSecond3: MhrSkeletonMotionPeak;
    angularVelocityRadPerSecond: MhrSkeletonMotionPeak;
    angularAccelerationRadPerSecond2: MhrSkeletonMotionPeak;
    angularJerkRadPerSecond3: MhrSkeletonMotionPeak;
  };
  interpretation: "sampled_kinematic_continuity_only_not_action_naturalness_or_biomechanical_validation";
  limitations: string[];
};

function magnitude(values: number[]): number {
  return Math.sqrt(values.reduce((sum, value) => sum + value * value, 0));
}
function summarize(values: number[]): MhrMotionMagnitudeStats {
  if (values.length === 0) return { sampleCount: 0, rms: 0, max: 0 };
  return { sampleCount: values.length,
    rms: Math.sqrt(values.reduce((sum, value) => sum + value * value, 0) / values.length),
    max: Math.max(...values) };
}
function differentiateVectors(samples: number[][], times: number[]): { values: number[][]; times: number[] } {
  const values: number[][] = [], midpoints: number[] = [];
  for (let i = 0; i < samples.length - 1; i += 1) {
    const dt = times[i + 1] - times[i];
    if (!Number.isFinite(dt) || dt <= 0) throw new Error("MHR skeleton sample times must be strictly increasing");
    values.push(samples[i].map((value, axis) => (samples[i + 1][axis] - value) / dt));
    midpoints.push((times[i] + times[i + 1]) / 2);
  }
  return { values, times: midpoints };
}

function quaternionMultiply(a: number[], b: number[]): number[] {
  return [
    a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1],
    a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0],
    a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3],
    a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2]
  ];
}
function quaternionAngularVelocityVector(a: number[], b: number[], durationSeconds: number): number[] {
  const dot = a.reduce((sum, value, index) => sum + value * b[index], 0);
  const shortestB = dot < 0 ? b.map((value) => -value) : b;
  const inverseA = [-a[0], -a[1], -a[2], a[3]];
  const delta = quaternionMultiply(shortestB, inverseA);
  const norm = magnitude(delta);
  if (!Number.isFinite(norm) || norm < 1e-8) throw new Error("MHR quaternion delta is degenerate");
  const normalized = delta.map((value) => value / norm);
  const vectorNorm = magnitude(normalized.slice(0, 3));
  if (vectorNorm < 1e-12) return [0, 0, 0];
  const angle = 2 * Math.atan2(vectorNorm, Math.max(-1, Math.min(1, normalized[3])));
  return normalized.slice(0, 3).map((value) => value / vectorNorm * angle / durationSeconds);
}
function peak(joints: MhrSkeletonJointContinuity[], select: (joint: MhrSkeletonJointContinuity) => number): MhrSkeletonMotionPeak {
  let selected = joints[0], value = select(joints[0]);
  for (const joint of joints.slice(1)) {
    const candidate = select(joint);
    if (candidate > value) { selected = joint; value = candidate; }
  }
  return { jointIndex: selected.jointIndex, jointName: selected.jointName, value };
}

/** Measures observed global skeleton trajectories; it reports sampled kinematics, not action quality. */
export function analyzeMhrSkeletonMotion(
  samples: MhrSkeletonMotionSample[],
  options: { samplesDecimated?: boolean } = {}
): MhrSkeletonMotionAnalysis {
  if (!Array.isArray(samples) || samples.length < 2 || samples.length > 4096) {
    throw new Error("MHR skeleton motion analysis requires 2 to 4096 observed samples");
  }
  let previousTime = -Infinity;
  let referenceNames: string[] | null = null, referenceParents: number[] | null = null;
  for (const [sampleIndex, sample] of samples.entries()) {
    if (!sample || !Number.isFinite(sample.timeMs) || sample.timeMs <= previousTime) {
      throw new Error("MHR skeleton sample timestamps must be finite and strictly increasing");
    }
    previousTime = sample.timeMs;
    validateMhrGlobalSkeleton(sample.skeleton);
    if (sample.skeleton.joint_count !== 127) throw new Error("MHR sample does not contain the required 127-joint rig");
    const names = sample.skeleton.joints.map((joint) => joint.name);
    const parents = sample.skeleton.joints.map((joint) => joint.parent_index);
    if (referenceNames && (names.some((name, index) => name !== referenceNames?.[index]) ||
        parents.some((parent, index) => parent !== referenceParents?.[index]))) {
      throw new Error("MHR samples changed the rig joint order or hierarchy at sample " + sampleIndex);
    }
    referenceNames = names; referenceParents = parents;
  }
  const times = samples.map((sample) => sample.timeMs / 1000);
  const perJoint: MhrSkeletonJointContinuity[] = [];
  for (let jointIndex = 0; jointIndex < 127; jointIndex += 1) {
    const positions = samples.map((sample) => sample.skeleton.joints[jointIndex].global_position_m);
    const rotations = samples.map((sample) => {
      const q = sample.skeleton.joints[jointIndex].global_rotation_xyzw;
      const norm = magnitude(q);
      if (!Number.isFinite(norm) || norm < 1e-8) throw new Error("MHR skeleton contains a degenerate quaternion");
      return q.map((value) => value / norm);
    });
    const velocity = differentiateVectors(positions, times);
    const acceleration = differentiateVectors(velocity.values, velocity.times);
    const jerk = differentiateVectors(acceleration.values, acceleration.times);
    const angularVelocityVectors: number[][] = [];
    let signTransitions = 0;
    for (let i = 0; i < rotations.length - 1; i += 1) {
      const dot = rotations[i].reduce((sum, value, axis) => sum + value * rotations[i + 1][axis], 0);
      if (dot < 0) signTransitions += 1;
      angularVelocityVectors.push(quaternionAngularVelocityVector(
        rotations[i], rotations[i + 1], times[i + 1] - times[i]
      ));
    }
    const angularAcceleration = differentiateVectors(angularVelocityVectors, velocity.times);
    const angularJerk = differentiateVectors(angularAcceleration.values, angularAcceleration.times);
    perJoint.push({
      jointIndex, jointName: referenceNames?.[jointIndex] ?? ("joint_" + jointIndex),
      translation: {
        velocityMPerSecond: summarize(velocity.values.map(magnitude)),
        accelerationMPerSecond2: summarize(acceleration.values.map(magnitude)),
        jerkMPerSecond3: summarize(jerk.values.map(magnitude))
      },
      rotation: {
        angularVelocityRadPerSecond: summarize(angularVelocityVectors.map(magnitude)),
        angularAccelerationRadPerSecond2: summarize(angularAcceleration.values.map(magnitude)),
        angularJerkRadPerSecond3: summarize(angularJerk.values.map(magnitude)),
        quaternionSignEquivalentTransitions: signTransitions
      }
    });
  }
  return {
    sampleCount: samples.length, jointCount: 127,
    sampledDurationMs: samples[samples.length - 1].timeMs - samples[0].timeMs,
    samplesDecimated: options.samplesDecimated === true,
    timestampBasis: "playback-sample-time-ms",
    derivativeMethod: "finite-difference-at-observed-sample-times",
    perJoint,
    peaks: {
      translationVelocityMPerSecond: peak(perJoint, (j) => j.translation.velocityMPerSecond.max),
      translationAccelerationMPerSecond2: peak(perJoint, (j) => j.translation.accelerationMPerSecond2.max),
      translationJerkMPerSecond3: peak(perJoint, (j) => j.translation.jerkMPerSecond3.max),
      angularVelocityRadPerSecond: peak(perJoint, (j) => j.rotation.angularVelocityRadPerSecond.max),
      angularAccelerationRadPerSecond2: peak(perJoint, (j) => j.rotation.angularAccelerationRadPerSecond2.max),
      angularJerkRadPerSecond3: peak(perJoint, (j) => j.rotation.angularJerkRadPerSecond3.max)
    },
    interpretation: "sampled_kinematic_continuity_only_not_action_naturalness_or_biomechanical_validation",
    limitations: [
      "Only successful runtime deform responses observed during playback are measured; dropped intermediate frames are not reconstructed.",
      ...(options.samplesDecimated ? ["Long-action memory protection decimated retained observations; short temporal details may be omitted."] : []),
      "Derivatives are finite differences at playback sample times, not continuous-time kinematics.",
      "Angular rates use shortest quaternion geodesic distance and avoid Euler-angle decomposition.",
      "Metrics do not verify action semantics, balance, ground contact, muscle forces, safety, or naturalness."
    ]
  };
}
