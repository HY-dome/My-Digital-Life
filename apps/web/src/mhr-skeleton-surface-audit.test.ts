import * as THREE from "three";
import { describe, expect, it } from "vitest";
import { auditMhrSkeletonSurfaceBounds } from "./mhr-skeleton-surface-audit";
import type { MhrGlobalSkeleton } from "./mhr-skeleton-transforms";

const I: [number, number, number, number] = [0, 0, 0, 1];
const makeSkeleton = (positions: Array<[number, number, number]>): MhrGlobalSkeleton => ({
  space: "global", coordinate_units: "meters", quaternion_order: "xyzw",
  scale_semantics: "uniform_multiplicative", joint_count: positions.length,
  joints: positions.map((position, index) => ({
    index, name: `joint_${index}`, parent_index: index === 0 ? -1 : 0,
    global_position_m: position, global_rotation_xyzw: I, global_scale: 1
  }))
});

describe("auditMhrSkeletonSurfaceBounds", () => {
  const bounds = new THREE.Box3(new THREE.Vector3(-1, 0, -0.5), new THREE.Vector3(1, 2, 0.5));

  it("counts joints inside the mesh bounds with a documented tolerance", () => {
    const result = auditMhrSkeletonSurfaceBounds(makeSkeleton([
      [0, 0, 0], [0, 1, 0], [0.2, 1.8, 0], [1.01, 1, 0]
    ]), bounds);
    expect(result.jointCount).toBe(4);
    expect(result.withinExpandedBoundsCount).toBe(4);
    expect(result.outsideExpandedBoundsCount).toBe(0);
    expect(result.coverageRatio).toBe(1);
    expect(result.toleranceMeters).toBeGreaterThan(0.005);
  });

  it("reports outlying joints and maximum distance without changing their positions", () => {
    const result = auditMhrSkeletonSurfaceBounds(makeSkeleton([
      [0, 0, 0], [2, 1, 0], [0, 3, 0]
    ]), bounds);
    expect(result.withinExpandedBoundsCount).toBe(1);
    expect(result.outsideExpandedBoundsCount).toBe(2);
    expect(result.maxOutsideDistanceMeters).toBeCloseTo(1);
  });

  it("rejects empty bounds and invalid tolerances", () => {
    expect(() => auditMhrSkeletonSurfaceBounds(
      makeSkeleton([[0, 0, 0]]), new THREE.Box3()
    )).toThrow(/non-empty/);
    expect(() => auditMhrSkeletonSurfaceBounds(
      makeSkeleton([[0, 0, 0]]), bounds, -1
    )).toThrow(/tolerance/);
  });
});
