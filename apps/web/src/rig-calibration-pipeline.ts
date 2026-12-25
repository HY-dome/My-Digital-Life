import {
  analyzeRigStructure,
  restRotationDifference,
  type ExplicitJointPair,
  type RigStructureReport
} from "./rig-structure-analysis";
import type {
  RigJointMapping,
  RigRetargetConfig,
  RigSkeleton
} from "./rig-retargeter";
import type { BasisCalibration } from "./coordinate-basis-calibration";

export type RestRotationCheck = {
  source: string;
  target: string;
  differenceRadians: number;
};

export type RigCalibrationReport = {
  structure: RigStructureReport;
  restRotations: RestRotationCheck[];
  canGenerateConfig: boolean;
};

/**
 * Audits explicitly approved pairs against source/target rest rigs.
 * Rotation differences are diagnostic: the retargeter preserves each target
 * rest rotation and applies source animation deltas in the calibrated basis.
 */
export function buildRigCalibrationReport(
  sourceRest: RigSkeleton,
  targetRest: RigSkeleton,
  approvedPairs: ExplicitJointPair[],
  options: { minLengthRatio?: number; maxLengthRatio?: number } = {}
): RigCalibrationReport {
  const structure = analyzeRigStructure(sourceRest, targetRest, approvedPairs, options);
  const sourceByName = new Map(sourceRest.joints.map((joint) => [joint.name, joint]));
  const targetByName = new Map(targetRest.joints.map((joint) => [joint.name, joint]));
  const restRotations = approvedPairs.map(({ source, target }) => {
    const sourceJoint = sourceByName.get(source);
    const targetJoint = targetByName.get(target);
    if (!sourceJoint || !targetJoint) {
      throw new Error(`Unknown approved joint pair: ${source} -> ${target}`);
    }
    return {
      source,
      target,
      differenceRadians: restRotationDifference(
        sourceJoint.quaternion,
        targetJoint.quaternion
      )
    };
  });
  return {
    structure,
    restRotations,
    canGenerateConfig: structure.compatible && approvedPairs.length > 0
  };
}

/**
 * Creates a retarget config only from caller-approved pairs and explicit
 * translation policies. This function never promotes name suggestions or
 * invents translation scales. The returned config still requires a runtime
 * sourceCurrent pose when the caller builds the final pose.
 */
export function createApprovedRetargetConfig(
  sourceRest: RigSkeleton,
  sourceCurrent: RigSkeleton,
  targetRest: RigSkeleton,
  approvedPairs: ExplicitJointPair[],
  translationPolicies: Record<string, { translationScale: number; allowTranslation: boolean }>,
  calibration: BasisCalibration,
  options: { minLengthRatio?: number; maxLengthRatio?: number } = {}
): RigRetargetConfig {
  const report = buildRigCalibrationReport(sourceRest, targetRest, approvedPairs, options);
  if (!report.canGenerateConfig) {
    throw new Error("Rig calibration failed; resolve hierarchy or bone-length diagnostics before generating a config");
  }
  if (!calibration || !Array.isArray(calibration.sourceToTargetQuaternion) ||
      calibration.sourceToTargetQuaternion.length !== 4 ||
      !calibration.sourceToTargetQuaternion.every(Number.isFinite) ||
      Math.hypot(...calibration.sourceToTargetQuaternion) < 1e-8) {
    throw new Error("A valid coordinate-basis calibration is required");
  }

  const mappings: RigJointMapping[] = approvedPairs.map(({ source, target }) => {
    const policy = translationPolicies[source];
    if (!policy || !Number.isFinite(policy.translationScale) ||
        policy.translationScale < 0 || typeof policy.allowTranslation !== "boolean") {
      throw new Error(`An explicit valid translation policy is required for ${source}`);
    }
    return {
      source,
      target,
      translationScale: policy.translationScale,
      allowTranslation: policy.allowTranslation
    };
  });

  return {
    sourceRest,
    sourceCurrent,
    targetRest,
    sourceToTargetBasis: [...calibration.sourceToTargetQuaternion] as [
      number, number, number, number
    ],
    mappings
  };
}
