import type { RigSkeleton } from "./rig-retargeter";
import type { TimestampedRigFrame } from "./timestamped-rig-pose-buffer";
import type { MhrBodyPoseMappingAudit } from "./mhr-body-pose-mapping-audit";
import {
  mujocoTrajectoryFramesToRigFrames,
  type MujocoExportedTrajectoryFrame
} from "./mujoco-trajectory-rig-adapter";
import { retargetMujocoBodyPoseToMhrRig } from "./mujoco-mhr-body-pose-retargeter";

export type MujocoMhrTrajectoryAdapterResult = {
  frames: TimestampedRigFrame[];
  sourceFrameCount: number;
  targetJointCount: number;
  mappedBodyCount: number;
  unmappedSourceBodyCount: number;
  untouchedTargetJointCount: number;
  status: "converted";
};

/**
 * Converts a complete exported MuJoCo trajectory into timestamped MHR-native
 * Rig frames using an explicitly audited body-pose map. The first source frame
 * is the source reference pose; the mapping review must have been validated
 * against that exact source keyframe and the supplied MHR target rest rig.
 */
export function mujocoTrajectoryToMhrTimestampedFrames(input: {
  frames: MujocoExportedTrajectoryFrame[];
  targetRest: RigSkeleton;
  mappingAudit: MhrBodyPoseMappingAudit;
}): MujocoMhrTrajectoryAdapterResult {
  if (!input || !input.mappingAudit || input.mappingAudit.status !== "ready") {
    throw new Error("MuJoCo → MHR trajectory conversion requires a ready body-pose mapping audit");
  }
  if (!input.targetRest || input.targetRest.joints.length !== 127) {
    throw new Error("MuJoCo → MHR trajectory conversion requires the reviewed MHR 127-joint rest rig");
  }
  const converted = mujocoTrajectoryFramesToRigFrames(input.frames);
  const frames = converted.frames.map(frame => {
    const retargeted = retargetMujocoBodyPoseToMhrRig({
      sourceRest: converted.sourceRest,
      sourceCurrent: frame.skeleton,
      targetRest: input.targetRest,
      mappingAudit: input.mappingAudit
    });
    return { timestampMs: frame.timestampMs, skeleton: retargeted.targetCurrent };
  });
  const first = retargetMujocoBodyPoseToMhrRig({
    sourceRest: converted.sourceRest,
    sourceCurrent: converted.sourceRest,
    targetRest: input.targetRest,
    mappingAudit: input.mappingAudit
  });
  const mappedBodyCount = first.mappedBodyCount;
  return {
    frames,
    sourceFrameCount: converted.frames.length,
    targetJointCount: input.targetRest.joints.length,
    mappedBodyCount,
    unmappedSourceBodyCount: first.unmappedSourceBodyCount,
    untouchedTargetJointCount: first.untouchedTargetJointCount,
    status: "converted"
  };
}
