import { buildRetargetPose, type RigJointMapping, type RigSkeleton } from "./rig-retargeter";

export type MhrSimulationPoseRequest = {
  requestId: string;
  targetRest: RigSkeleton;
  targetCurrent: RigSkeleton;
};

/**
 * Build a viewport-ready MHR pose request from one simulation rig frame.
 * The caller must provide an explicitly reviewed one-to-one retarget profile;
 * no joint names, parent relationships or coordinate basis are inferred.
 */
export function createMhrSimulationPoseRequest(input: {
  requestId: string;
  sourceRest: RigSkeleton;
  sourceCurrent: RigSkeleton;
  targetRest: RigSkeleton;
  sourceToTargetBasis: [number, number, number, number];
  mappings: RigJointMapping[];
}): MhrSimulationPoseRequest {
  if (typeof input.requestId !== "string" || !input.requestId.trim()) {
    throw new Error("MHR simulation pose request requires a unique request ID");
  }
  if (!input.targetRest || !Array.isArray(input.targetRest.joints) ||
      input.targetRest.joints.length !== 127) {
    throw new Error("MHR simulation retargeting requires a 127-joint target rest rig");
  }
  const targetCurrent = buildRetargetPose({
    sourceRest: input.sourceRest,
    sourceCurrent: input.sourceCurrent,
    targetRest: input.targetRest,
    sourceToTargetBasis: input.sourceToTargetBasis,
    mappings: input.mappings
  });
  return {
    requestId: input.requestId,
    targetRest: input.targetRest,
    targetCurrent: { joints: targetCurrent }
  };
}


/**
 * Builds one MHR request from a timestamped simulation-rig frame.
 * The caller must supply a reviewed source rest pose, target rest rig, basis and
 * one-to-one joint profile; timestamp transport and playback remain caller-owned.
 */
export function createMhrSimulationPoseRequestFromRigFrame(input: {
  requestId: string;
  frame: import("./timestamped-rig-pose-buffer").TimestampedRigFrame;
  sourceRest: RigSkeleton;
  targetRest: RigSkeleton;
  sourceToTargetBasis: [number, number, number, number];
  mappings: RigJointMapping[];
}): MhrSimulationPoseRequest {
  if (!input.frame || !Number.isFinite(input.frame.timestampMs)) {
    throw new Error("MHR simulation rig frame requires a finite timestamp");
  }
  return createMhrSimulationPoseRequest({
    requestId: input.requestId,
    sourceRest: input.sourceRest,
    sourceCurrent: input.frame.skeleton,
    targetRest: input.targetRest,
    sourceToTargetBasis: input.sourceToTargetBasis,
    mappings: input.mappings
  });
}
