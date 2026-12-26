import * as THREE from "three";
import { validateMhrGlobalSkeleton, type MhrGlobalSkeleton } from "./mhr-skeleton-transforms";

export type MhrSkeletonSurfaceBoundsAudit = {
  jointCount: number;
  withinExpandedBoundsCount: number;
  outsideExpandedBoundsCount: number;
  coverageRatio: number;
  toleranceMeters: number;
  maxOutsideDistanceMeters: number;
};

/**
 * Compares MHR global joint positions with the exact local-space bounds of
 * the native MHR mesh. This is a coordinate-space diagnostic, not a skinning
 * or anatomical correctness test.
 */
export function auditMhrSkeletonSurfaceBounds(
  skeleton: MhrGlobalSkeleton,
  meshBounds: THREE.Box3,
  relativeTolerance = 0.02,
  minimumToleranceMeters = 0.005
): MhrSkeletonSurfaceBoundsAudit {
  validateMhrGlobalSkeleton(skeleton);
  if (!(meshBounds instanceof THREE.Box3) || meshBounds.isEmpty()) {
    throw new Error("MHR surface bounds must be a non-empty Box3");
  }
  if (!Number.isFinite(relativeTolerance) || relativeTolerance < 0 ||
      !Number.isFinite(minimumToleranceMeters) || minimumToleranceMeters < 0) {
    throw new Error("MHR surface bounds tolerance must be finite and non-negative");
  }
  const values = [
    meshBounds.min.x, meshBounds.min.y, meshBounds.min.z,
    meshBounds.max.x, meshBounds.max.y, meshBounds.max.z
  ];
  if (!values.every(Number.isFinite)) throw new Error("MHR surface bounds contain non-finite values");

  const diagonal = meshBounds.getSize(new THREE.Vector3()).length();
  const toleranceMeters = Math.max(diagonal * relativeTolerance, minimumToleranceMeters);
  const expanded = meshBounds.clone().expandByScalar(toleranceMeters);
  let withinExpandedBoundsCount = 0;
  let maxOutsideDistanceMeters = 0;
  for (const joint of skeleton.joints) {
    const point = new THREE.Vector3(...joint.global_position_m);
    if (expanded.containsPoint(point)) {
      withinExpandedBoundsCount += 1;
      continue;
    }
    const nearest = point.clone().clamp(meshBounds.min, meshBounds.max);
    maxOutsideDistanceMeters = Math.max(maxOutsideDistanceMeters, point.distanceTo(nearest));
  }
  const outsideExpandedBoundsCount = skeleton.joints.length - withinExpandedBoundsCount;
  return {
    jointCount: skeleton.joints.length,
    withinExpandedBoundsCount,
    outsideExpandedBoundsCount,
    coverageRatio: withinExpandedBoundsCount / skeleton.joints.length,
    toleranceMeters,
    maxOutsideDistanceMeters
  };
}
