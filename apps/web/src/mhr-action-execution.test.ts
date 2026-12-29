import { describe, expect, it } from "vitest";
import {
  createMhrActionExecution,
  transitionMhrActionExecution
} from "./mhr-action-execution";

describe("MHR action execution lifecycle", () => {
  it("creates a queued execution with a stable request identity", () => {
    expect(createMhrActionExecution("req-1", "WAVE", "clip-wave")).toEqual({
      requestId: "req-1", action: "WAVE", clipId: "clip-wave",
      status: "queued", revision: 0, detail: null
    });
  });

  it("records running and completed as separate transitions", () => {
    const queued = createMhrActionExecution("req-2", "SIT", "clip-sit");
    const running = transitionMhrActionExecution(queued, "running");
    const completed = transitionMhrActionExecution(running, "completed");
    expect([running.status, running.revision]).toEqual(["running", 1]);
    expect([completed.status, completed.revision]).toEqual(["completed", 2]);
  });

  it("requires a reason for failed and cancelled outcomes", () => {
    const queued = createMhrActionExecution("req-3", "WALK", "clip-walk");
    expect(() => transitionMhrActionExecution(queued, "failed")).toThrow(/requires a reason/);
    expect(transitionMhrActionExecution(queued, "failed", "MHR inference failed").detail)
      .toBe("MHR inference failed");
    expect(transitionMhrActionExecution(queued, "cancelled", "Emergency stop").status)
      .toBe("cancelled");
  });

  it("rejects impossible transitions and reopening terminal executions", () => {
    const queued = createMhrActionExecution("req-4", "TURN", "clip-turn");
    expect(() => transitionMhrActionExecution(queued, "completed")).toThrow(/Invalid MHR action transition/);
    const completed = transitionMhrActionExecution(
      transitionMhrActionExecution(queued, "running"), "completed"
    );
    expect(() => transitionMhrActionExecution(completed, "running")).toThrow(/terminal/);
  });

  it("does not mutate the previous execution snapshot", () => {
    const queued = createMhrActionExecution("req-5", "LOOK", "clip-look");
    const running = transitionMhrActionExecution(queued, "running");
    expect(queued.status).toBe("queued");
    expect(queued.revision).toBe(0);
    expect(running.status).toBe("running");
  });
  it("tracks pause and resume without treating either as completion", () => {
    const queued = createMhrActionExecution("req-pause", "WAVE", "clip-wave");
    const running = transitionMhrActionExecution(queued, "running");
    const paused = transitionMhrActionExecution(running, "paused", "Paused by user.");
    const resumed = transitionMhrActionExecution(paused, "running");
    const cancelled = transitionMhrActionExecution(paused, "cancelled", "Emergency stop.");
    expect([paused.status, paused.revision]).toEqual(["paused", 2]);
    expect([resumed.status, resumed.revision]).toEqual(["running", 3]);
    expect(cancelled.status).toBe("cancelled");
    expect(() => transitionMhrActionExecution(cancelled, "running")).toThrow(/terminal/);
  });

  it("preserves structured motion continuity evidence through terminal transition", () => {
    const running = transitionMhrActionExecution(createMhrActionExecution("req-motion", "WALK", "clip-walk"), "running");
    const evidence = {
      sampleCount: 2, jointCount: 127 as const, rootJointIndex: 0, sampledDurationMs: 1000,
      samplesDecimated: false,
      samplingQuality: { intervalCount: 1, minIntervalMs: 1000, medianIntervalMs: 1000, maxIntervalMs: 1000, maxGapStartMs: 0, maxGapEndMs: 1000 },
      warnings: ["至少需要 3 帧才能估计加速度；当前加速度和 jerk 不可用。"],
      timestampBasis: "playback-sample-time-ms" as const,
      derivativeMethod: "finite-difference-at-observed-sample-times" as const, perJoint: [],
      peaks: {
        rootRelativeVelocityMPerSecond: { available: true, jointIndex: 1, jointName: "joint_1", value: 1, peakSampleIndex: 0, peakTimeMs: 500 },
        rootRelativeAccelerationMPerSecond2: { available: false, jointIndex: null, jointName: null, value: null, peakSampleIndex: null, peakTimeMs: null },
        rootRelativeJerkMPerSecond3: { available: false, jointIndex: null, jointName: null, value: null, peakSampleIndex: null, peakTimeMs: null },
        rootRelativeAngularVelocityRadPerSecond: { available: false, jointIndex: null, jointName: null, value: null, peakSampleIndex: null, peakTimeMs: null },
        rootRelativeAngularAccelerationRadPerSecond2: { available: false, jointIndex: null, jointName: null, value: null, peakSampleIndex: null, peakTimeMs: null },
        rootRelativeAngularJerkRadPerSecond3: { available: false, jointIndex: null, jointName: null, value: null, peakSampleIndex: null, peakTimeMs: null },
        translationVelocityMPerSecond: { available: true, jointIndex: 0, jointName: "root", value: 1, peakSampleIndex: 0, peakTimeMs: 500 },
        translationAccelerationMPerSecond2: { available: false, jointIndex: null, jointName: null, value: null, peakSampleIndex: null, peakTimeMs: null },
        translationJerkMPerSecond3: { available: false, jointIndex: null, jointName: null, value: null, peakSampleIndex: null, peakTimeMs: null },
        angularVelocityRadPerSecond: { available: true, jointIndex: 0, jointName: "root", value: 0, peakSampleIndex: 0, peakTimeMs: 500 },
        angularAccelerationRadPerSecond2: { available: false, jointIndex: null, jointName: null, value: null, peakSampleIndex: null, peakTimeMs: null },
        angularJerkRadPerSecond3: { available: false, jointIndex: null, jointName: null, value: null, peakSampleIndex: null, peakTimeMs: null }
      },
      interpretation: "sampled_kinematic_continuity_only_not_action_naturalness_or_biomechanical_validation" as const,
      limitations: []
    };
    const completed = transitionMhrActionExecution({ ...running, motionContinuity: evidence }, "completed");
    expect(completed.motionContinuity).toBe(evidence);
  });
  it("rejects completion directly from a paused execution", () => {
    const paused = transitionMhrActionExecution(
      transitionMhrActionExecution(
        createMhrActionExecution("req-paused-complete", "SIT", "clip-sit"),
        "running"
      ),
      "paused",
      "Paused."
    );
    expect(() => transitionMhrActionExecution(paused, "completed")).toThrow(/Invalid MHR action transition/);
  });

});
