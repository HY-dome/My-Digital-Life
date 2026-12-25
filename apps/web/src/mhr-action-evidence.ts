import type { MhrGlobalSkeleton } from "./mhr-skeleton-transforms";

export type MhrActionPoseEvidence = {
  source: "mhr-deform-response";
  verification: "unverified";
  capturedAt: string;
  frameTimeMs: number;
  jointCount: number;
  rootJoint: {
    name: string;
    positionMeters: [number, number, number];
    rotationXyzw: [number, number, number, number];
  };
  limitation: "No action-specific target skeleton or tolerance has been configured.";
};

/**
 * Records the skeleton returned by the MHR deformation service for the final
 * animation frame. This is runtime-output evidence only; without a separately
 * reviewed target pose and tolerance it must never be treated as pose reached.
 */
export function createMhrActionPoseEvidence(
  skeleton: MhrGlobalSkeleton,
  frameTimeMs: number,
  capturedAt = new Date().toISOString()
): MhrActionPoseEvidence {
  if (!skeleton || skeleton.space !== "global" || skeleton.coordinate_units !== "meters" ||
      skeleton.quaternion_order !== "xyzw" || !Array.isArray(skeleton.joints) ||
      !Number.isSafeInteger(skeleton.joint_count) || skeleton.joint_count !== skeleton.joints.length ||
      !Number.isFinite(frameTimeMs) || frameTimeMs < 0 ||
      typeof capturedAt !== "string" || !Number.isFinite(Date.parse(capturedAt))) {
    throw new Error("MHR final-frame skeleton evidence is malformed");
  }
  const roots = skeleton.joints.filter((joint) => joint.parent_index === -1);
  if (roots.length !== 1) throw new Error("MHR final-frame skeleton must contain exactly one root joint");
  const root = roots[0];
  if (!root.name.trim() || !Array.isArray(root.global_position_m) || root.global_position_m.length !== 3 ||
      !root.global_position_m.every(Number.isFinite) || !Array.isArray(root.global_rotation_xyzw) ||
      root.global_rotation_xyzw.length !== 4 || !root.global_rotation_xyzw.every(Number.isFinite)) {
    throw new Error("MHR root-joint transform evidence is malformed");
  }
  return {
    source: "mhr-deform-response",
    verification: "unverified",
    capturedAt,
    frameTimeMs,
    jointCount: skeleton.joint_count,
    rootJoint: {
      name: root.name,
      positionMeters: [...root.global_position_m] as [number, number, number],
      rotationXyzw: [...root.global_rotation_xyzw] as [number, number, number, number]
    },
    limitation: "No action-specific target skeleton or tolerance has been configured."
  };
}

/** Compact, auditable text that fits the API's 1,000-character result-detail field. */
export function describeMhrActionPoseEvidence(evidence: MhrActionPoseEvidence): string {
  const root = evidence.rootJoint;
  return [
    "Animation completed; final MHR deformation response accepted.",
    `Pose verification: ${evidence.verification}.`,
    `Evidence: ${evidence.source}; ${evidence.jointCount} joints; frame ${evidence.frameTimeMs} ms; captured ${evidence.capturedAt}.`,
    `Root ${root.name} position (m): ${root.positionMeters.map((value) => value.toFixed(4)).join(", ")}.`,
    evidence.limitation
  ].join(" ");
}
