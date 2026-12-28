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


/** Shape returned by the authenticated server-side latest-body-pose readback endpoint. */
export type PersistedMhrBodyPoseDocument = {
  schema: "digital-life.body-rig-pose.v1";
  rig: {
    joint_count: number;
    hierarchy: Array<{ index: number; name: string; parent_index: number }>;
    rest_pose: Array<{ local_position_m: number[]; local_rotation_xyzw: number[]; local_scale: number }>;
  };
  pose: {
    revision: number;
    root_position_m: number[];
    local_transforms: Array<{
      index: number;
      name: string;
      parent_index: number;
      local_position_m: number[];
      local_rotation_xyzw: number[];
      local_scale: number;
    }>;
  };
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function finiteVector(value: unknown, length: number): value is number[] {
  return Array.isArray(value) && value.length === length &&
    value.every((component) => typeof component === "number" && Number.isFinite(component));
}

function sameQuaternion(a: number[], b: number[]): boolean {
  const normA = Math.hypot(...a);
  const normB = Math.hypot(...b);
  if (normA < 1e-8 || normB < 1e-8) return false;
  const dot = Math.abs(a.reduce((sum, value, index) => sum + value * b[index], 0) / (normA * normB));
  return Math.abs(1 - dot) <= 1e-5;
}

/**
 * Converts a persisted server-side MHR-native BodyPoseRecord into a viewport
 * request only when its 127-joint topology and rest pose exactly match the
 * currently loaded native MHR rig. Root translation is rejected because this
 * identity bridge currently handles joint rotations only.
 */
export function createMhrNativeSimulationPoseRequestFromPersistedPose(input: {
  requestId: string;
  document: unknown;
  targetRest: RigSkeleton;
}): MhrSimulationPoseRequest {
  if (!input || typeof input.requestId !== "string" || !input.requestId.trim()) {
    throw new Error("Persisted MHR pose bridge requires a request ID");
  }
  const document = input.document;
  if (!isRecord(document) || document.schema !== "digital-life.body-rig-pose.v1" ||
      !isRecord(document.rig) || !isRecord(document.pose)) {
    throw new Error("Unsupported persisted MHR body pose document");
  }
  const rig = document.rig;
  const pose = document.pose;
  if (rig.joint_count !== MHR_JOINT_COUNT ||
      !Array.isArray(rig.hierarchy) || rig.hierarchy.length !== MHR_JOINT_COUNT ||
      !Array.isArray(rig.rest_pose) || rig.rest_pose.length !== MHR_JOINT_COUNT ||
      !Array.isArray(pose.local_transforms) || pose.local_transforms.length !== MHR_JOINT_COUNT ||
      !Number.isSafeInteger(pose.revision) || (pose.revision as number) < 1) {
    throw new Error("Persisted MHR body pose must contain a complete 127-joint rig and pose revision");
  }
  if (!finiteVector(pose.root_position_m, 3) ||
      pose.root_position_m.some((value) => Math.abs(value) > 1e-6)) {
    throw new Error("Persisted MHR root translation is not supported by the current rotation-only bridge");
  }
  if (!input.targetRest || !Array.isArray(input.targetRest.joints) ||
      input.targetRest.joints.length !== MHR_JOINT_COUNT) {
    throw new Error("Persisted MHR pose target must be the loaded native 127-joint rig");
  }

  const currentJoints: RigSkeleton["joints"] = [];
  for (let index = 0; index < MHR_JOINT_COUNT; index++) {
    const hierarchy = rig.hierarchy[index];
    const rest = rig.rest_pose[index];
    const current = pose.local_transforms[index];
    const target = input.targetRest.joints[index];
    if (!isRecord(hierarchy) || !isRecord(rest) || !isRecord(current) ||
        hierarchy.index !== index || current.index !== index ||
        hierarchy.name !== target.name || current.name !== target.name ||
        hierarchy.parent_index !== target.parentIndex || current.parent_index !== target.parentIndex) {
      throw new Error("Persisted MHR body pose topology must exactly match the loaded native rig");
    }
    const restPosition = rest.local_position_m;
    const restRotation = rest.local_rotation_xyzw;
    const restScale = rest.local_scale;
    const currentPosition = current.local_position_m;
    const currentRotation = current.local_rotation_xyzw;
    const currentScale = current.local_scale;
    if (!finiteVector(restPosition, 3) || !finiteVector(restRotation, 4) ||
        typeof restScale !== "number" || !Number.isFinite(restScale) ||
        !finiteVector(currentPosition, 3) || !finiteVector(currentRotation, 4) ||
        typeof currentScale !== "number" || !Number.isFinite(currentScale)) {
      throw new Error(`Persisted MHR pose has invalid transforms at joint ${index}`);
    }
    if (restPosition.some((value, axis) => Math.abs(value - target.position[axis]) > 1e-4) ||
        !sameQuaternion(restRotation, target.quaternion) ||
        Math.abs(restScale - target.scale[0]) > 1e-5 ||
        Math.abs(target.scale[0] - target.scale[1]) > 1e-5 ||
        Math.abs(target.scale[1] - target.scale[2]) > 1e-5) {
      throw new Error("Persisted MHR rest pose does not match the loaded native rig");
    }
    if (Math.abs(currentScale - restScale) > 1e-5 ||
        Math.abs(currentScale - target.scale[0]) > 1e-5) {
      throw new Error(`Persisted MHR pose contains an unsupported scale change at joint ${index}`);
    }
    const rotationNorm = Math.hypot(...currentRotation);
    if (Math.abs(rotationNorm - 1) > 1e-3) {
      throw new Error(`Persisted MHR pose quaternion is not normalized at joint ${index}`);
    }
    currentJoints.push({
      name: target.name,
      parentIndex: target.parentIndex,
      position: [...currentPosition] as [number, number, number],
      quaternion: [...currentRotation] as [number, number, number, number],
      scale: [currentScale, currentScale, currentScale]
    });
  }
  return createMhrNativeSimulationPoseRequest({
    requestId: input.requestId,
    targetRest: input.targetRest,
    targetCurrent: { joints: currentJoints }
  });
}
