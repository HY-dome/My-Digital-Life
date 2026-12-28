import { describe, expect, it } from "vitest";
import { canCreateDraftPlan, type CognitionAudit } from "./CognitionPanel";

function audit(overrides: Partial<CognitionAudit> = {}): CognitionAudit {
  return {
    cycle_id: "cycle-1",
    status: "completed",
    objective: "Review safe next action",
    deterministic_safety_review: {
      decision: "cleared_for_owner_review",
      plan_creation_authorized: true,
      execution_authorized: false,
      blockers: [],
      missing_evidence: [],
    },
    proposals: [
      { proposal_id: "planner-1", role: "planner", status: "completed", review_status: "approved", proposal: { summary: "Observe the room", plan_steps: [{ action: "OBSERVE", description: "Inspect." }] } },
      { proposal_id: "safety-1", role: "safety", status: "completed", review_status: "approved", proposal: { summary: "No unsafe step." } },
    ],
    ...overrides,
  };
}

describe("cognition plan creation gate", () => {
  it("allows draft conversion only after planner, safety, and deterministic gate approval", () => {
    expect(canCreateDraftPlan(audit())).toBe(true);
  });

  it("blocks conversion while either owner review is pending", () => {
    const value = audit();
    value.proposals[1].review_status = "pending";
    expect(canCreateDraftPlan(value)).toBe(false);
  });

  it("blocks conversion when the deterministic gate has not authorized plan creation", () => {
    expect(canCreateDraftPlan(audit({
      deterministic_safety_review: {
        decision: "needs_more_observation",
        plan_creation_authorized: false,
        execution_authorized: false,
      },
    }))).toBe(false);
  });

  it("never treats execution authorization as part of proposal approval", () => {
    expect(canCreateDraftPlan(audit({
      deterministic_safety_review: {
        decision: "cleared_for_owner_review",
        plan_creation_authorized: true,
        execution_authorized: true,
      },
    }))).toBe(false);
  });
});
