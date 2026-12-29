import { describe, expect, it } from "vitest";
import {
  canPromoteExperienceCandidate,
  experienceCandidateStatusLabel,
  type ExperienceCandidate
} from "./BodyActionExperienceReviewPanel";

function candidate(overrides: Partial<ExperienceCandidate> = {}): ExperienceCandidate {
  return {
    candidate_id: "candidate-123",
    plan_id: "plan-123",
    candidate_sha256: "a".repeat(64),
    failed_step: 2,
    candidate: { failure_reason: "安全门禁未通过" },
    status: "pending_review",
    promoted_memory_id: null,
    ...overrides
  };
}

describe("body action experience review", () => {
  it("allows memory promotion only after owner approval and before an existing link", () => {
    expect(canPromoteExperienceCandidate(candidate({ status: "pending_review" }))).toBe(false);
    expect(canPromoteExperienceCandidate(candidate({ status: "approved" }))).toBe(true);
    expect(canPromoteExperienceCandidate(candidate({ status: "approved", promoted_memory_id: "memory-1" }))).toBe(false);
    expect(canPromoteExperienceCandidate(candidate({ status: "rejected" }))).toBe(false);
  });

  it("uses readable labels for known review states and preserves unknown states", () => {
    expect(experienceCandidateStatusLabel("pending_review")).toBe("等待主人审核");
    expect(experienceCandidateStatusLabel("approved")).toBe("已审核通过");
    expect(experienceCandidateStatusLabel("future_state")).toBe("future_state");
  });
});
