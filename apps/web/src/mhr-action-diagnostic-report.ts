import type { MhrActionExecution } from "./mhr-action-execution";

export type MhrActionDiagnosticReport = {
  schemaVersion: 1;
  reportType: "mhr_action_diagnostic";
  generatedAt: string;
  modelFamily: string;
  execution: Pick<MhrActionExecution, "requestId" | "action" | "clipId" | "status" | "revision" | "detail"> &
    Partial<Pick<MhrActionExecution, "poseEvidence" | "motionContinuity" | "semanticValidation">>;
  measurementBoundary: {
    rawSkeletonSamplesIncluded: false;
    source: "real_mhr_runtime_deform_response_samples" | "runtime_pose_evidence";
    interpretation: "sampled_kinematic_continuity_only_not_action_naturalness_or_biomechanical_validation";
    limitations: string[];
  };
};

export function createMhrActionDiagnosticReport(
  execution: MhrActionExecution,
  modelFamily: string,
  generatedAt = new Date().toISOString()
): MhrActionDiagnosticReport {
  if (!execution || execution.status !== "completed") {
    throw new Error("Only a completed MHR action execution can be exported as a diagnostic report");
  }
  if (typeof modelFamily !== "string" || !modelFamily.trim()) {
    throw new Error("MHR diagnostic report requires a model family");
  }
  if (typeof generatedAt !== "string" || !Number.isFinite(Date.parse(generatedAt))) {
    throw new Error("MHR diagnostic report timestamp is invalid");
  }
  if (!execution.poseEvidence && !execution.motionContinuity && !execution.semanticValidation) {
    throw new Error("MHR diagnostic report requires at least one runtime evidence section");
  }
  const limitations = [
    "The report contains derived evidence and summary metrics, not raw per-frame skeleton payloads.",
    "Observed samples include only successful runtime deform responses; dropped intermediate frames are not reconstructed.",
    "Sampled kinematic metrics do not establish action semantics, balance, ground contact, muscle forces, naturalness, or biomechanical safety."
  ];
  if (execution.motionContinuity) limitations.push(...execution.motionContinuity.limitations);
  if (execution.semanticValidation) limitations.push(execution.semanticValidation.interpretation);
  return {
    schemaVersion: 1,
    reportType: "mhr_action_diagnostic",
    generatedAt,
    modelFamily,
    execution: {
      requestId: execution.requestId,
      action: execution.action,
      clipId: execution.clipId,
      status: execution.status,
      revision: execution.revision,
      detail: execution.detail,
      ...(execution.poseEvidence ? { poseEvidence: execution.poseEvidence } : {}),
      ...(execution.motionContinuity ? { motionContinuity: execution.motionContinuity } : {}),
      ...(execution.semanticValidation ? { semanticValidation: execution.semanticValidation } : {})
    },
    measurementBoundary: {
      rawSkeletonSamplesIncluded: false,
      source: execution.motionContinuity ? "real_mhr_runtime_deform_response_samples" : "runtime_pose_evidence",
      interpretation: "sampled_kinematic_continuity_only_not_action_naturalness_or_biomechanical_validation",
      limitations: [...new Set(limitations)]
    }
  };
}

export function serializeMhrActionDiagnosticReport(
  execution: MhrActionExecution,
  modelFamily: string,
  generatedAt?: string
): string {
  return JSON.stringify(createMhrActionDiagnosticReport(execution, modelFamily, generatedAt), null, 2);
}
