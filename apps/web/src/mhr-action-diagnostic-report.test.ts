import { describe, expect, it } from "vitest";
import { createMhrActionExecution, transitionMhrActionExecution, type MhrActionExecution } from "./mhr-action-execution";
import { createMhrActionDiagnosticReport, serializeMhrActionDiagnosticReport } from "./mhr-action-diagnostic-report";
import type { MhrSkeletonMotionAnalysis } from "./mhr-skeleton-motion-analysis";

function completedExecution(withMotion = true): MhrActionExecution {
  const queued = createMhrActionExecution("request-123", "WALK", "clip-walk-01");
  const running = transitionMhrActionExecution(queued, "running");
  const completed = transitionMhrActionExecution(running, "completed", "动作播放完成");
  return {
    ...completed,
    ...(withMotion ? {
      motionContinuity: {
        sampleCount: 4, jointCount: 127, rootJointIndex: 0, sampledDurationMs: 3000, samplesDecimated: false,
        samplingQuality: { intervalCount: 3, minIntervalMs: 500, medianIntervalMs: 1000, maxIntervalMs: 1500, maxGapStartMs: 500, maxGapEndMs: 2000 },
        warnings: [],
        timestampBasis: "playback-sample-time-ms", derivativeMethod: "finite-difference-at-observed-sample-times",
        perJoint: [], peaks: {
          rootRelativeVelocityMPerSecond: { available: true, jointIndex: 1, jointName: "joint_1", value: 1, peakSampleIndex: 1, peakTimeMs: 1250 },
          rootRelativeAccelerationMPerSecond2: { available: true, jointIndex: 1, jointName: "joint_1", value: 1, peakSampleIndex: 0, peakTimeMs: 1000 },
          rootRelativeJerkMPerSecond3: { available: true, jointIndex: 1, jointName: "joint_1", value: 0, peakSampleIndex: 0, peakTimeMs: 1500 },
          rootRelativeAngularVelocityRadPerSecond: { available: true, jointIndex: 1, jointName: "joint_1", value: 0.5, peakSampleIndex: 1, peakTimeMs: 1250 },
          rootRelativeAngularAccelerationRadPerSecond2: { available: true, jointIndex: 1, jointName: "joint_1", value: 0.25, peakSampleIndex: 0, peakTimeMs: 1000 },
          rootRelativeAngularJerkRadPerSecond3: { available: true, jointIndex: 1, jointName: "joint_1", value: 0.1, peakSampleIndex: 0, peakTimeMs: 1500 },
          translationVelocityMPerSecond: { available: true, jointIndex: 1, jointName: "joint_1", value: 2, peakSampleIndex: 1, peakTimeMs: 1250 },
          translationAccelerationMPerSecond2: { available: true, jointIndex: 1, jointName: "joint_1", value: 1, peakSampleIndex: 0, peakTimeMs: 1000 },
          translationJerkMPerSecond3: { available: true, jointIndex: 1, jointName: "joint_1", value: 0, peakSampleIndex: 0, peakTimeMs: 1500 },
          angularVelocityRadPerSecond: { available: true, jointIndex: 1, jointName: "joint_1", value: 1, peakSampleIndex: 0, peakTimeMs: 250 },
          angularAccelerationRadPerSecond2: { available: true, jointIndex: 1, jointName: "joint_1", value: 0, peakSampleIndex: 0, peakTimeMs: 750 },
          angularJerkRadPerSecond3: { available: true, jointIndex: 1, jointName: "joint_1", value: 0, peakSampleIndex: 0, peakTimeMs: 1000 }
        },
        interpretation: "sampled_kinematic_continuity_only_not_action_naturalness_or_biomechanical_validation",
        limitations: ["测试数据仅用于验证报告结构。"]
      } as MhrSkeletonMotionAnalysis
    } : {})
  };
}

describe("MHR action diagnostic report", () => {
  it("exports completed execution evidence with explicit measurement boundaries", () => {
    const report = createMhrActionDiagnosticReport(completedExecution(), "mhr-v1.2.2", "2026-12-30T12:00:00.000Z");
    expect(report.schemaVersion).toBe(1);
    expect(report.execution.action).toBe("WALK");
    expect(report.execution.motionContinuity?.sampleCount).toBe(4);
    expect(report.measurementBoundary.rawSkeletonSamplesIncluded).toBe(false);
    expect(report.measurementBoundary.source).toBe("real_mhr_runtime_deform_response_samples");
  });

  it("serializes a machine-readable JSON report", () => {
    const json = serializeMhrActionDiagnosticReport(completedExecution(), "mhr-v1.2.2");
    const parsed = JSON.parse(json);
    expect(parsed.reportType).toBe("mhr_action_diagnostic");
    expect(parsed.execution.requestId).toBe("request-123");
  });

  it("rejects incomplete or non-completed executions and invalid metadata", () => {
    const queued = createMhrActionExecution("request-queued", "IDLE", "clip-idle");
    expect(() => createMhrActionDiagnosticReport(queued, "mhr-v1.2.2")).toThrow(/completed/);
    expect(() => createMhrActionDiagnosticReport(completedExecution(), " ")).toThrow(/model family/);
    expect(() => createMhrActionDiagnosticReport(completedExecution(), "mhr-v1.2.2", "not-a-date")).toThrow(/timestamp/);
    expect(() => createMhrActionDiagnosticReport(completedExecution(false), "mhr-v1.2.2")).toThrow(/runtime evidence/);
  });
});
