import { validateMhrGlobalSkeleton, type MhrGlobalSkeleton } from "./mhr-skeleton-transforms";

export type MhrSkeletonMotionSample = { timeMs: number; skeleton: MhrGlobalSkeleton };
export type MhrMotionMagnitudeStats = { sampleCount: number; available: boolean; rms: number | null; max: number | null; peakSampleIndex: number | null; peakTimeMs: number | null };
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
export type MhrSkeletonMotionPeak = { available: boolean; jointIndex: number | null; jointName: string | null; value: number | null; peakSampleIndex: number | null; peakTimeMs: number | null };
export type MhrMotionSamplingQuality = { intervalCount: number; minIntervalMs: number; medianIntervalMs: number; maxIntervalMs: number; maxGapStartMs: number; maxGapEndMs: number };
export type MhrSkeletonMotionAnalysis = {
  sampleCount: number; jointCount: 127; sampledDurationMs: number; samplesDecimated: boolean;
  samplingQuality: MhrMotionSamplingQuality; warnings: string[];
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
  return Math.hypot(...values);
}
function summarize(values: number[], times: number[]): MhrMotionMagnitudeStats {
  if (values.length === 0) return { sampleCount: 0, available: false, rms: null, max: null, peakSampleIndex: null, peakTimeMs: null };
  if (values.length !== times.length || values.some((value) => !Number.isFinite(value) || value < 0)) throw new Error("MHR motion derivative magnitudes or timestamps are invalid");
  const peakSampleIndex = values.reduce((selected, value, index) => value > values[selected] ? index : selected, 0);
  return { sampleCount: values.length, available: true, rms: Math.hypot(...values) / Math.sqrt(values.length), max: values[peakSampleIndex], peakSampleIndex, peakTimeMs: times[peakSampleIndex] * 1000 };
}
function differentiateVectors(samples: number[][], times: number[]): { values: number[][]; times: number[] } {
  const values: number[][] = [], midpoints: number[] = [];
  for (let i = 0; i < samples.length - 1; i += 1) {
    const dt = times[i + 1] - times[i];
    if (!Number.isFinite(dt) || dt <= 0) throw new Error("MHR skeleton sample times must be strictly increasing");
    const derivative = samples[i].map((value, axis) => (samples[i + 1][axis] - value) / dt);
    if (derivative.some((value) => !Number.isFinite(value))) throw new Error("MHR motion derivative overflowed or produced a non-finite value");
    const midpoint = (times[i] + times[i + 1]) / 2;
    if (!Number.isFinite(midpoint)) throw new Error("MHR motion derivative timestamp is not finite");
    values.push(derivative);
    midpoints.push(midpoint);
  }
  return { values, times: midpoints };
}
function summarizeSampling(timesMs: number[]): MhrMotionSamplingQuality {
  const intervals = timesMs.slice(1).map((time, index) => time - timesMs[index]);
  if (!intervals.length) throw new Error("MHR sampling quality requires at least two timestamps");
  const sorted = [...intervals].sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  const median = sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
  const maxIndex = intervals.reduce((selected, value, index) => value > intervals[selected] ? index : selected, 0);
  return { intervalCount: intervals.length, minIntervalMs: sorted[0], medianIntervalMs: median, maxIntervalMs: intervals[maxIndex], maxGapStartMs: timesMs[maxIndex], maxGapEndMs: timesMs[maxIndex + 1] };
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
function peak(joints: MhrSkeletonJointContinuity[], select: (joint: MhrSkeletonJointContinuity) => MhrMotionMagnitudeStats): MhrSkeletonMotionPeak {
  const candidates = joints.map((joint) => ({ joint, stats: select(joint) })).filter((item) => item.stats.available);
  if (!candidates.length) return { available: false, jointIndex: null, jointName: null, value: null, peakSampleIndex: null, peakTimeMs: null };
  const selected = candidates.reduce((best, item) => item.stats.max! > best.stats.max! ? item : best);
  return { available: true, jointIndex: selected.joint.jointIndex, jointName: selected.joint.jointName, value: selected.stats.max, peakSampleIndex: selected.stats.peakSampleIndex, peakTimeMs: selected.stats.peakTimeMs };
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
        velocityMPerSecond: summarize(velocity.values.map(magnitude), velocity.times),
        accelerationMPerSecond2: summarize(acceleration.values.map(magnitude), acceleration.times),
        jerkMPerSecond3: summarize(jerk.values.map(magnitude), jerk.times)
      },
      rotation: {
        angularVelocityRadPerSecond: summarize(angularVelocityVectors.map(magnitude), velocity.times),
        angularAccelerationRadPerSecond2: summarize(angularAcceleration.values.map(magnitude), angularAcceleration.times),
        angularJerkRadPerSecond3: summarize(angularJerk.values.map(magnitude), angularJerk.times),
        quaternionSignEquivalentTransitions: signTransitions
      }
    });
  }
  const timestampsMs = samples.map((sample) => sample.timeMs);
  const samplingQuality = summarizeSampling(timestampsMs);
  const warnings = [...(options.samplesDecimated ? ["长动作样本已降采样，未观测到的中间运动不会被重建。"] : [])];
  if (samples.length < 3) warnings.push("至少需要 3 帧才能估计加速度；当前加速度和 jerk 不可用。");
  else if (samples.length < 4) warnings.push("至少需要 4 帧才能估计 jerk；当前 jerk 不可用。");
  return {
    sampleCount: samples.length, jointCount: 127,
    sampledDurationMs: samples[samples.length - 1].timeMs - samples[0].timeMs,
    samplesDecimated: options.samplesDecimated === true, samplingQuality, warnings,
    timestampBasis: "playback-sample-time-ms",
    derivativeMethod: "finite-difference-at-observed-sample-times",
    perJoint,
    peaks: {
      translationVelocityMPerSecond: peak(perJoint, (j) => j.translation.velocityMPerSecond),
      translationAccelerationMPerSecond2: peak(perJoint, (j) => j.translation.accelerationMPerSecond2),
      translationJerkMPerSecond3: peak(perJoint, (j) => j.translation.jerkMPerSecond3),
      angularVelocityRadPerSecond: peak(perJoint, (j) => j.rotation.angularVelocityRadPerSecond),
      angularAccelerationRadPerSecond2: peak(perJoint, (j) => j.rotation.angularAccelerationRadPerSecond2),
      angularJerkRadPerSecond3: peak(perJoint, (j) => j.rotation.angularJerkRadPerSecond3)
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
