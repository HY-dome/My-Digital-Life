import { validateMhrActionSemanticProfile, type MhrActionSemanticProfile } from "./mhr-action-semantic-validation";
import {
  validateMhrMotionClip,
  type MhrMotionClip,
  type MhrPoseParameterLimit
} from "./mhr-motion-timeline";

/** Life actions that may be backed by an MHR motion clip. PAUSE and STOP are safety controls, not clips. */
export const MHR_CLIP_ACTIONS = ["IDLE", "WALK", "TURN", "SIT", "STAND", "WAVE", "LOOK"] as const;
export type MhrClipAction = typeof MHR_CLIP_ACTIONS[number];

export type MhrActionRuntimeMetadata = {
  modelFamily: string;
  identityMin: number;
  identityMax: number;
  poseLimits: MhrPoseParameterLimit[];
};

export type MhrActionBinding = {
  action: MhrClipAction;
  clipId: string;
  modelFamily: string;
  source: "runtime-capture" | "validated-import";
  loop: "repeat" | "once";
  returnToIdle: boolean;
  semanticProfile?: MhrActionSemanticProfile;
  semanticReview: {
    status: "human-reviewed";
    reviewer: string;
    reviewedAt: string;
    notes: string;
  };
  clip: MhrMotionClip;
};

export type MhrActionResolution =
  | { available: true; action: MhrClipAction; binding: MhrActionBinding }
  | {
      available: false;
      action: string;
      reason:
        | "unsupported-action"
        | "missing-binding"
        | "invalid-binding"
        | "invalid-runtime-metadata"
        | "model-family-mismatch"
        | "invalid-clip"
        | "no-motion-data"
        | "invalid-semantic-profile";
      detail: string;
    };

function hasAnimatedChannels(clip: MhrMotionClip): boolean {
  const first = clip.keyframes[0];
  return clip.keyframes.slice(1).some((frame) =>
    frame.modelParameters.some((value, index) => value !== first.modelParameters[index]) ||
    frame.faceExpressionCoeffs.some((value, index) => value !== first.faceExpressionCoeffs[index])
  );
}

/**
 * Resolves an action only when an explicit, curator-supplied binding points to a clip
 * that validates against the active runtime metadata. This validates the data contract;
 * it does not prove that a clip's motion semantically matches its action label.
 */
export function resolveMhrActionBinding(
  action: string,
  bindings: Partial<Record<MhrClipAction, MhrActionBinding>>,
  metadata: MhrActionRuntimeMetadata
): MhrActionResolution {
  if (!MHR_CLIP_ACTIONS.includes(action as MhrClipAction)) {
    return { available: false, action, reason: "unsupported-action", detail: "Action is not an MHR clip action." };
  }
  const actionId = action as MhrClipAction;
  if (!metadata || typeof metadata.modelFamily !== "string" || !metadata.modelFamily.trim() ||
      !Number.isFinite(metadata.identityMin) || !Number.isFinite(metadata.identityMax) ||
      metadata.identityMin >= metadata.identityMax || !Array.isArray(metadata.poseLimits) ||
      metadata.poseLimits.length !== 204) {
    return { available: false, action, reason: "invalid-runtime-metadata", detail: "Complete active MHR model and pose-limit metadata is required." };
  }
  const binding = bindings?.[actionId];
  if (binding === undefined) {
    return { available: false, action, reason: "missing-binding", detail: `No verified clip binding is registered for ${actionId}.` };
  }
  if (!binding || typeof binding !== "object" || binding.action !== actionId ||
      typeof binding.clipId !== "string" || !binding.clipId.trim() ||
      typeof binding.modelFamily !== "string" || !binding.modelFamily.trim() ||
      !["runtime-capture", "validated-import"].includes(binding.source) ||
      !["repeat", "once"].includes(binding.loop) || typeof binding.returnToIdle !== "boolean" ||
      !binding.semanticReview || binding.semanticReview.status !== "human-reviewed" ||
      typeof binding.semanticReview.reviewer !== "string" || !binding.semanticReview.reviewer.trim() ||
      typeof binding.semanticReview.reviewedAt !== "string" || !Number.isFinite(Date.parse(binding.semanticReview.reviewedAt)) ||
      typeof binding.semanticReview.notes !== "string" || !binding.semanticReview.notes.trim()) {
    return { available: false, action, reason: "invalid-binding", detail: "Action binding metadata is incomplete or inconsistent." };
  }
  if (binding.semanticProfile !== undefined) {
    try {
      validateMhrActionSemanticProfile(binding.semanticProfile, actionId, metadata.modelFamily);
    } catch (error) {
      return { available: false, action, reason: "invalid-semantic-profile",
        detail: error instanceof Error ? error.message : "MHR semantic profile is invalid." };
    }
  }
  if (binding.modelFamily !== metadata.modelFamily) {
    return { available: false, action, reason: "model-family-mismatch", detail: "Action clip was authored for a different MHR model family." };
  }
  try {
    validateMhrMotionClip(binding.clip, {
      identityMin: metadata.identityMin,
      identityMax: metadata.identityMax,
      poseLimits: metadata.poseLimits
    });
  } catch (error) {
    return {
      available: false,
      action,
      reason: "invalid-clip",
      detail: error instanceof Error ? error.message : "MHR action clip validation failed."
    };
  }
  if (actionId !== "IDLE" && !hasAnimatedChannels(binding.clip)) {
    return {
      available: false,
      action,
      reason: "no-motion-data",
      detail: `The ${actionId} clip contains no changing pose or facial-expression channels.`
    };
  }
  return { available: true, action: actionId, binding };
}
