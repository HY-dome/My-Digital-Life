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
});
