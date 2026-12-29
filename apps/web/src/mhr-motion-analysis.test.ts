import { describe, expect, it } from "vitest";
import { analyzeMhrMotionClip } from "./mhr-motion-analysis";
import type { MhrMotionClip, MhrPoseParameterLimit } from "./mhr-motion-timeline";

const frame = (timeMs: number, poseIndex7 = 0, expressionIndex2 = 0, identityIndex0 = 0) => {
  const identityCoeffs = Array(45).fill(0);
  const modelParameters = Array(204).fill(0);
  const faceExpressionCoeffs = Array(72).fill(0);
  identityCoeffs[0] = identityIndex0;
  modelParameters[7] = poseIndex7;
  faceExpressionCoeffs[2] = expressionIndex2;
  return { timeMs, identityCoeffs, modelParameters, faceExpressionCoeffs };
};

const limits: MhrPoseParameterLimit[] = Array.from(
  { length: 204 }, () => ({ bounded: true, min: -2, max: 2 })
);

describe("MHR motion coefficient analysis", () => {
  it("measures per-channel displacement and velocity using actual interval durations", () => {
    const clip: MhrMotionClip = {
      version: 1,
      durationMs: 1200,
      keyframes: [
        frame(0),
        frame(400, 0.4, -0.4, 0.2),
        frame(1200, 1.2, 0, 0.2)
      ]
    };
    const result = analyzeMhrMotionClip(clip, { poseLimits: limits });
    expect(result.frameCount).toBe(3);
    expect(result.intervalCount).toBe(2);
    expect(result.sampledDurationMs).toBe(1200);
    expect(result.pose.maxAbsDelta).toBeCloseTo(0.8);
    expect(result.pose.maxAbsVelocityPerSecond).toBeCloseTo(1);
    expect(result.pose.peakParameterIndex).toBe(7);
    expect(result.pose.peakIntervalIndex).toBe(1);
    expect(result.identity.maxAbsVelocityPerSecond).toBeCloseTo(0.5);
    expect(result.faceExpression.maxAbsVelocityPerSecond).toBeCloseTo(1);
    expect(result.measurementSpace).toBe("coefficient-space");
    expect(result.interpretation).toBe("not_a_biomechanical_or_semantic_quality_score");
  });

  it("reports zero motion without inventing a peak parameter", () => {
    const clip: MhrMotionClip = {
      version: 1, durationMs: 1000, keyframes: [frame(0), frame(1000)]
    };
    const result = analyzeMhrMotionClip(clip, { poseLimits: limits });
    expect(result.pose.maxAbsDelta).toBe(0);
    expect(result.pose.rmsVelocityPerSecond).toBe(0);
    expect(result.pose.peakParameterIndex).toBeNull();
    expect(result.pose.peakIntervalIndex).toBeNull();
  });

  it("rejects malformed or out-of-range clips before reporting metrics", () => {
    const clip: MhrMotionClip = {
      version: 1, durationMs: 1000, keyframes: [frame(0), frame(1000, 3)]
    };
    expect(() => analyzeMhrMotionClip(clip, { poseLimits: limits })).toThrow(/outside its explicit MHR range/);
  });
});
