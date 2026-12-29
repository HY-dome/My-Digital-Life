import type { MhrClipAction } from "./mhr-action-contract";
import type { MhrActionPoseEvidence } from "./mhr-action-evidence";
import type { MhrSkeletonMotionAnalysis } from "./mhr-skeleton-motion-analysis";
import type { MhrActionSemanticValidation } from "./mhr-action-semantic-validation";

export type MhrActionExecutionStatus = "queued" | "running" | "paused" | "completed" | "failed" | "cancelled";

export type MhrActionExecution = {
  requestId: string;
  action: MhrClipAction;
  clipId: string;
  status: MhrActionExecutionStatus;
  revision: number;
  detail: string | null;
  poseEvidence?: MhrActionPoseEvidence;
  motionContinuity?: MhrSkeletonMotionAnalysis;
  semanticValidation?: MhrActionSemanticValidation;
};

const TERMINAL: ReadonlySet<MhrActionExecutionStatus> = new Set(["completed", "failed", "cancelled"]);

export function createMhrActionExecution(
  requestId: string,
  action: MhrClipAction,
  clipId: string
): MhrActionExecution {
  if (typeof requestId !== "string" || !requestId.trim() ||
      typeof clipId !== "string" || !clipId.trim()) {
    throw new Error("MHR action execution requires a request ID and clip ID");
  }
  return { requestId, action, clipId, status: "queued", revision: 0, detail: null };
}

/** Enforces a monotonic execution lifecycle; terminal states cannot be reopened. */
export function transitionMhrActionExecution(
  current: MhrActionExecution,
  next: MhrActionExecutionStatus,
  detail: string | null = null
): MhrActionExecution {
  if (!current || !Number.isSafeInteger(current.revision) || current.revision < 0) {
    throw new Error("MHR action execution state is malformed");
  }
  if (TERMINAL.has(current.status)) {
    throw new Error(`MHR action execution is terminal: ${current.status}`);
  }
  const allowed =
    (current.status === "queued" && ["running", "failed", "cancelled"].includes(next)) ||
    (current.status === "running" && ["paused", "completed", "failed", "cancelled"].includes(next)) ||
    (current.status === "paused" && ["running", "failed", "cancelled"].includes(next));
  if (!allowed) throw new Error(`Invalid MHR action transition: ${current.status} -> ${next}`);
  if ((next === "failed" || next === "cancelled") &&
      (typeof detail !== "string" || !detail.trim())) {
    throw new Error(`MHR action transition to ${next} requires a reason`);
  }
  return { ...current, status: next, revision: current.revision + 1, detail };
}
