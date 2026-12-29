import {
  validateMhrMotionClip,
  type MhrMotionClip,
  type MhrMotionValidationOptions
} from "./mhr-motion-timeline";

export type MhrMotionChannelAnalysis = {
  rmsDelta: number;
  maxAbsDelta: number;
  rmsVelocityPerSecond: number;
  maxAbsVelocityPerSecond: number;
  peakParameterIndex: number | null;
  peakIntervalIndex: number | null;
};

export type MhrMotionAnalysis = {
  frameCount: number;
  intervalCount: number;
  clipDurationMs: number;
  sampledDurationMs: number;
  identity: MhrMotionChannelAnalysis;
  pose: MhrMotionChannelAnalysis;
  faceExpression: MhrMotionChannelAnalysis;
  measurementSpace: "coefficient-space";
  interpretation: "not_a_biomechanical_or_semantic_quality_score";
};

type VectorSelector = (frame: MhrMotionClip["keyframes"][number]) => number[];

function analyzeChannel(
  frames: MhrMotionClip["keyframes"],
  select: VectorSelector
): MhrMotionChannelAnalysis {
  let squaredDeltaSum = 0;
  let squaredVelocitySum = 0;
  let sampleCount = 0;
  let maxAbsDelta = 0;
  let maxAbsVelocityPerSecond = 0;
  let peakParameterIndex: number | null = null;
  let peakIntervalIndex: number | null = null;

  for (let intervalIndex = 0; intervalIndex < frames.length - 1; intervalIndex += 1) {
    const left = select(frames[intervalIndex]);
    const right = select(frames[intervalIndex + 1]);
    const durationSeconds = (frames[intervalIndex + 1].timeMs - frames[intervalIndex].timeMs) / 1000;
    for (let parameterIndex = 0; parameterIndex < left.length; parameterIndex += 1) {
      const delta = right[parameterIndex] - left[parameterIndex];
      const absoluteDelta = Math.abs(delta);
      const absoluteVelocity = absoluteDelta / durationSeconds;
      squaredDeltaSum += delta * delta;
      squaredVelocitySum += absoluteVelocity * absoluteVelocity;
      sampleCount += 1;
      maxAbsDelta = Math.max(maxAbsDelta, absoluteDelta);
      if (absoluteVelocity > maxAbsVelocityPerSecond) {
        maxAbsVelocityPerSecond = absoluteVelocity;
        peakParameterIndex = parameterIndex;
        peakIntervalIndex = intervalIndex;
      }
    }
  }

  return {
    rmsDelta: sampleCount ? Math.sqrt(squaredDeltaSum / sampleCount) : 0,
    maxAbsDelta,
    rmsVelocityPerSecond: sampleCount ? Math.sqrt(squaredVelocitySum / sampleCount) : 0,
    maxAbsVelocityPerSecond,
    peakParameterIndex,
    peakIntervalIndex
  };
}

/**
 * Measures changes in the clip's coefficient space. It intentionally does not
 * classify an action as natural, safe, biomechanically plausible, or semantically correct.
 */
export function analyzeMhrMotionClip(
  clip: MhrMotionClip,
  options: MhrMotionValidationOptions = {}
): MhrMotionAnalysis {
  validateMhrMotionClip(clip, options);
  const frames = clip.keyframes;
  return {
    frameCount: frames.length,
    intervalCount: frames.length - 1,
    clipDurationMs: clip.durationMs,
    sampledDurationMs: frames[frames.length - 1].timeMs - frames[0].timeMs,
    identity: analyzeChannel(frames, (frame) => frame.identityCoeffs),
    pose: analyzeChannel(frames, (frame) => frame.modelParameters),
    faceExpression: analyzeChannel(frames, (frame) => frame.faceExpressionCoeffs),
    measurementSpace: "coefficient-space",
    interpretation: "not_a_biomechanical_or_semantic_quality_score"
  };
}
