import type { MhrClipAction } from "./mhr-action-contract";
import { mhrGlobalSkeletonToLocal, type MhrGlobalSkeleton } from "./mhr-skeleton-transforms";

export type MhrActionPoseEvidence = {
  source: "mhr-deform-response";
  action: MhrClipAction;
  clipId: string;
  verification: "unverified";
  capturedAt: string;
  frameTimeMs: number;
  targetPoseParameters: {
    count: 204;
    fingerprint: string;
    fingerprintAlgorithm: "fnv1a32-non-cryptographic";
    nonZeroCount: number;
    min: number;
    max: number;
  };
  returnedSkeleton: {
    topologyFingerprint: string;
    topologyFingerprintAlgorithm: "fnv1a32-non-cryptographic";
    jointCount: number;
    rootJoint: {
      name: string;
      positionMeters: [number, number, number];
      rotationXyzw: [number, number, number, number];
    };
  };
  limitation: "MHR pose-parameter to joint-target calibration and action-specific tolerances are not configured.";
};

function fingerprint(value: string): string {
  let hash = 0x811c9dc5;
  for (let index = 0; index < value.length; index += 1) {
    hash ^= value.charCodeAt(index);
    hash = Math.imul(hash, 0x01000193);
  }
  return (hash >>> 0).toString(16).padStart(8, "0");
}

/** Correlates the final requested pose vector with the returned MHR skeleton; not a pose verifier. */
export function createMhrActionPoseEvidence(
  action: MhrClipAction,
  clipId: string,
  targetPoseParameters: number[],
  skeleton: MhrGlobalSkeleton,
  frameTimeMs: number,
  capturedAt = new Date().toISOString()
): MhrActionPoseEvidence {
  if (typeof action !== "string" || !action.trim() ||
      typeof clipId !== "string" || !clipId.trim() ||
      !Array.isArray(targetPoseParameters) || targetPoseParameters.length !== 204 ||
      !targetPoseParameters.every(Number.isFinite) ||
      !Number.isFinite(frameTimeMs) || frameTimeMs < 0 ||
      typeof capturedAt !== "string" || !Number.isFinite(Date.parse(capturedAt))) {
    throw new Error("MHR final-frame action or target parameter evidence is malformed");
  }
  const localJoints = mhrGlobalSkeletonToLocal(skeleton);
  const roots = skeleton.joints.filter((joint) => joint.parent_index === -1);
  if (roots.length !== 1) throw new Error("MHR final-frame skeleton must contain exactly one root joint");
  const root = roots[0];
  const rotationLength = Math.hypot(...root.global_rotation_xyzw);
  if (!root.name.trim() || !root.global_position_m.every(Number.isFinite) ||
      !root.global_rotation_xyzw.every(Number.isFinite) || rotationLength < 1e-8) {
    throw new Error("MHR root-joint transform evidence is malformed");
  }
  const canonicalParameters = targetPoseParameters.map((value) => value.toPrecision(12)).join(",");
  const topology = localJoints.map((joint) => `${joint.index}:${joint.name}:${joint.parent_index}`).join("|");
  return {
    source: "mhr-deform-response", action, clipId, verification: "unverified", capturedAt, frameTimeMs,
    targetPoseParameters: {
      count: 204,
      fingerprint: fingerprint(canonicalParameters),
      fingerprintAlgorithm: "fnv1a32-non-cryptographic",
      nonZeroCount: targetPoseParameters.filter((value) => value !== 0).length,
      min: Math.min(...targetPoseParameters),
      max: Math.max(...targetPoseParameters)
    },
    returnedSkeleton: {
      topologyFingerprint: fingerprint(topology),
      topologyFingerprintAlgorithm: "fnv1a32-non-cryptographic",
      jointCount: skeleton.joint_count,
      rootJoint: {
        name: root.name,
        positionMeters: [...root.global_position_m] as [number, number, number],
        rotationXyzw: [...root.global_rotation_xyzw] as [number, number, number, number]
      }
    },
    limitation: "MHR pose-parameter to joint-target calibration and action-specific tolerances are not configured."
  };
}

export function describeMhrActionPoseEvidence(evidence: MhrActionPoseEvidence): string {
  const root = evidence.returnedSkeleton.rootJoint;
  return [
    `Animation ${evidence.action} completed; clip ${evidence.clipId}.`,
    `Pose verification: ${evidence.verification}.`,
    `Target parameters: ${evidence.targetPoseParameters.count}; fingerprint ${evidence.targetPoseParameters.fingerprint}; non-zero ${evidence.targetPoseParameters.nonZeroCount}; range [${evidence.targetPoseParameters.min.toFixed(4)}, ${evidence.targetPoseParameters.max.toFixed(4)}].`,
    `Returned skeleton: ${evidence.returnedSkeleton.jointCount} joints; topology ${evidence.returnedSkeleton.topologyFingerprint}; frame ${evidence.frameTimeMs} ms; captured ${evidence.capturedAt}.`,
    `Root ${root.name} position (m): ${root.positionMeters.map((value) => value.toFixed(4)).join(", ")}.`,
    evidence.limitation
  ].join(" ");
}
