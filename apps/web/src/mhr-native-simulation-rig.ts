import type { RigJointMapping, RigSkeleton } from "./rig-retargeter";
import type { SkeletonJointDefinition } from "./human-skeleton-hierarchy";
import { evaluateSkeletonWorldPoses } from "./human-skeleton-hierarchy";
import { mhrGlobalSkeletonToLocal, type MhrGlobalSkeleton } from "./mhr-skeleton-transforms";
import { createMhrSimulationPoseRequest, type MhrSimulationPoseRequest } from "./mhr-simulation-retarget-request";

const MHR_JOINT_COUNT = 127;
const IDENTITY_BASIS: [number, number, number, number] = [0, 0, 0, 1];

/**
 * Builds a simulation skeleton directly from MHR's own neutral local rig.
 * This is an identity-coordinate bridge, not an anatomical retarget from GLB.
 * The caller must still supply reviewed actuator axes, limits and body properties.
 */
export function createMhrNativeSimulationSkeleton(rig: RigSkeleton): {
  skeleton: SkeletonJointDefinition[];
  rigJointNames: Record<string, string>;
} {
  if (!rig || !Array.isArray(rig.joints) || rig.joints.length !== MHR_JOINT_COUNT) {
    throw new Error("MHR-native simulation requires the actual 127-joint MHR rig");
  }
  const names = new Set<string>();
  const rigJointNames: Record<string, string> = {};
  const skeleton = rig.joints.map((joint, index) => {
    if (!joint || typeof joint.name !== "string" || !joint.name.trim() || names.has(joint.name)) {
      throw new Error(`MHR rig has an invalid or duplicate joint name at index ${index}`);
    }
    names.add(joint.name);
    if (!Number.isInteger(joint.parentIndex) || joint.parentIndex < -1 ||
        joint.parentIndex >= MHR_JOINT_COUNT || joint.parentIndex === index) {
      throw new Error(`MHR rig has an invalid parent index at joint ${joint.name}`);
    }
    if (!Array.isArray(joint.position) || joint.position.length !== 3 ||
        !joint.position.every(Number.isFinite) ||
        !Array.isArray(joint.quaternion) || joint.quaternion.length !== 4 ||
        !joint.quaternion.every(Number.isFinite) || Math.hypot(...joint.quaternion) < 1e-8 ||
        !Array.isArray(joint.scale) || joint.scale.length !== 3 ||
        !joint.scale.every(Number.isFinite) ||
        joint.scale.some(value => Math.abs(value - 1) > 1e-5)) {
      throw new Error(`MHR rig transform is invalid or non-unit-scaled at joint ${joint.name}`);
    }
    const jointId = `mhr:${joint.name}`;
    rigJointNames[jointId] = joint.name;
    return {
      joint_id: jointId,
      parent_joint_id: joint.parentIndex === -1 ? null : `mhr:${rig.joints[joint.parentIndex].name}`,
      local_position_m: { x: joint.position[0], y: joint.position[1], z: joint.position[2] },
      local_orientation: {
        x: joint.quaternion[0], y: joint.quaternion[1],
        z: joint.quaternion[2], w: joint.quaternion[3]
      }
    };
  });
  evaluateSkeletonWorldPoses(skeleton);
  return { skeleton, rigJointNames };
}

/**
 * Converts the real MHR runtime global skeleton response into the RigSkeleton
 * contract used by the native simulation adapter. MHR owns the coordinate basis.
 */
export function mhrGlobalSkeletonToRigSkeleton(skeleton: MhrGlobalSkeleton): RigSkeleton {
  const local = mhrGlobalSkeletonToLocal(skeleton);
  return {
    joints: local.map(joint => ({
      name: joint.name,
      parentIndex: joint.parent_index,
      position: [...joint.local_position_m] as [number, number, number],
      quaternion: [...joint.local_rotation_xyzw] as [number, number, number, number],
      scale: [joint.local_scale, joint.local_scale, joint.local_scale]
    }))
  };
}

/** Builds a simulation skeleton directly from an MHR runtime skeleton response. */
export function createMhrNativeSimulationSkeletonFromGlobal(skeleton: MhrGlobalSkeleton): {
  skeleton: SkeletonJointDefinition[];
  rigJointNames: Record<string, string>;
} {
  return createMhrNativeSimulationSkeleton(mhrGlobalSkeletonToRigSkeleton(skeleton));
}

/** Creates a full identity mapping only when source and target are the same MHR rig. */
export function createMhrNativeIdentityMappings(rig: RigSkeleton): RigJointMapping[] {
  if (!rig || !Array.isArray(rig.joints) || rig.joints.length !== MHR_JOINT_COUNT) {
    throw new Error("MHR identity mapping requires the actual 127-joint MHR rig");
  }
  const names = new Set<string>();
  return rig.joints.map((joint, index) => {
    if (!joint || typeof joint.name !== "string" || !joint.name.trim() || names.has(joint.name) ||
        !Number.isInteger(joint.parentIndex) || joint.parentIndex < -1 ||
        joint.parentIndex >= MHR_JOINT_COUNT || joint.parentIndex === index) {
      throw new Error(`MHR identity mapping has an invalid joint at index ${index}`);
    }
    names.add(joint.name);
    return {
      source: joint.name,
      target: joint.name,
      translationScale: 1,
      allowTranslation: false
    };
  });
}

/**
 * Converts a simulation frame already expressed in the MHR native rig basis into
 * the existing viewport request contract. No GLB or cross-model mapping is used.
 */
export function createMhrNativeSimulationPoseRequest(input: {
  requestId: string;
  targetRest: RigSkeleton;
  targetCurrent: RigSkeleton;
}): MhrSimulationPoseRequest {
  return createMhrSimulationPoseRequest({
    requestId: input.requestId,
    sourceRest: input.targetRest,
    sourceCurrent: input.targetCurrent,
    targetRest: input.targetRest,
    sourceToTargetBasis: IDENTITY_BASIS,
    mappings: createMhrNativeIdentityMappings(input.targetRest)
  });
}


/**
 * Converts one timestamped simulation frame already expressed in the exact MHR
 * native rig topology into a viewport request. No cross-rig mapping is inferred.
 */
export function createMhrNativeSimulationPoseRequestFromRigFrame(input: {
  requestId: string;
  frame: import("./timestamped-rig-pose-buffer").TimestampedRigFrame;
  targetRest: RigSkeleton;
}): MhrSimulationPoseRequest {
  if (!input.frame || !Number.isFinite(input.frame.timestampMs)) {
    throw new Error("MHR native simulation frame requires a finite timestamp");
  }
  if (!input.targetRest || input.targetRest.joints.length !== MHR_JOINT_COUNT ||
      !input.frame.skeleton || input.frame.skeleton.joints.length !== MHR_JOINT_COUNT) {
    throw new Error("MHR native simulation frame and rest rig must both contain 127 joints");
  }
  for (let index = 0; index < MHR_JOINT_COUNT; index++) {
    const rest = input.targetRest.joints[index];
    const current = input.frame.skeleton.joints[index];
    if (current.name !== rest.name || current.parentIndex !== rest.parentIndex) {
      throw new Error("MHR native simulation frame topology must exactly match the reviewed rest rig");
    }
  }
  return createMhrNativeSimulationPoseRequest({
    requestId: input.requestId,
    targetRest: input.targetRest,
    targetCurrent: input.frame.skeleton
  });
}
