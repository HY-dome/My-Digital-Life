import {
  analyzeMhrActionSemanticProfile,
  fingerprintMhrRigTopology,
  validateMhrActionSemanticProfile,
  type MhrActionSemanticFeature,
  type MhrActionSemanticProfile,
  type MhrActionSemanticValidation
} from "./mhr-action-semantic-validation";
import type { MhrClipAction } from "./mhr-action-contract";
import type { MhrSkeletonMotionSample } from "./mhr-skeleton-motion-analysis";
import { validateMhrGlobalSkeleton } from "./mhr-skeleton-transforms";

export type MhrActionSemanticCalibrationDraft = {
  action: MhrClipAction;
  modelFamily: string;
  referenceClipId: string;
  reviewer: string;
  notes: string;
  features: unknown;
};

export type MhrActionSemanticCalibrationResult = {
  profile: MhrActionSemanticProfile;
  validation: MhrActionSemanticValidation;
};

/** Creates a profile only from a complete, non-decimated real-runtime reference playback. */
export function createMhrActionSemanticProfileFromReference(
  draft: MhrActionSemanticCalibrationDraft,
  samples: MhrSkeletonMotionSample[],
  options: { samplesDecimated?: boolean; reviewedAt?: string } = {}
): MhrActionSemanticCalibrationResult {
  if (!draft || typeof draft.modelFamily !== "string" || !draft.modelFamily.trim() ||
      typeof draft.referenceClipId !== "string" || !draft.referenceClipId.trim() ||
      typeof draft.reviewer !== "string" || !draft.reviewer.trim() ||
      typeof draft.notes !== "string" || !draft.notes.trim()) {
    throw new Error("Semantic calibration requires model family, reference clip, reviewer, and review notes");
  }
  if (!Array.isArray(samples) || samples.length < 2) {
    throw new Error("At least two successful real-runtime skeleton samples are required for calibration");
  }
  if (options.samplesDecimated === true) {
    throw new Error("Decimated playback samples cannot be used to author a semantic calibration profile");
  }
  const firstSkeleton = samples[0].skeleton;
  validateMhrGlobalSkeleton(firstSkeleton);
  if (firstSkeleton.joint_count !== 127) throw new Error("Semantic calibration requires the 127-joint runtime rig");
  const reviewedAt = options.reviewedAt ?? new Date().toISOString();
  const profile = validateMhrActionSemanticProfile({
    version: 1,
    action: draft.action,
    modelFamily: draft.modelFamily,
    rigTopologyFingerprint: fingerprintMhrRigTopology(firstSkeleton),
    calibration: {
      referenceClipId: draft.referenceClipId,
      reviewer: draft.reviewer.trim(),
      reviewedAt,
      notes: draft.notes.trim()
    },
    features: draft.features as MhrActionSemanticFeature[]
  }, draft.action, draft.modelFamily);
  const validation = analyzeMhrActionSemanticProfile(profile, draft.action, draft.modelFamily, samples);
  if (validation.status !== "within_calibrated_envelope") {
    throw new Error("Reference playback does not fit the proposed calibration envelope: " + validation.status + ". " + validation.detail);
  }
  return { profile, validation };
}
