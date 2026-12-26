import * as THREE from "three";
import { describe, expect, it } from "vitest";
import { MhrSkeletonOverlay } from "./mhr-skeleton-overlay";
import type { MhrGlobalSkeleton } from "./mhr-skeleton-transforms";

const I: [number, number, number, number] = [0, 0, 0, 1];
const skeleton = (positions: Array<[number, number, number]>, parents: number[]): MhrGlobalSkeleton => ({
  space: "global", coordinate_units: "meters", quaternion_order: "xyzw",
  scale_semantics: "uniform_multiplicative", joint_count: positions.length,
  joints: positions.map((position, index) => ({
    index, name: `joint_${index}`, parent_index: parents[index],
    global_position_m: position, global_rotation_xyzw: I, global_scale: 1
  }))
});

describe("MhrSkeletonOverlay", () => {
  it("draws all joints and parent-child edges without requiring parent-first array order", () => {
    const overlay = new MhrSkeletonOverlay(skeleton(
      [[1, 1, 0], [0, 0, 0], [2, 1, 0]],
      [1, -1, 1]
    ));
    const points = overlay.group.getObjectByName("MHR_SKELETON_JOINT_POINTS") as THREE.Points;
    const bones = overlay.group.getObjectByName("MHR_SKELETON_BONE_LINES") as THREE.LineSegments;
    expect(points.geometry.getAttribute("position").count).toBe(3);
    expect(bones.geometry.getAttribute("position").count).toBe(4);
    expect(Array.from(bones.geometry.getAttribute("position").array)).toEqual([
      0, 0, 0, 1, 1, 0,
      0, 0, 0, 2, 1, 0
    ]);
    overlay.dispose();
  });

  it("updates point and bone positions for each new skeleton frame", () => {
    const overlay = new MhrSkeletonOverlay(skeleton([[0, 0, 0], [0, 1, 0]], [-1, 0]));
    const points = overlay.group.getObjectByName("MHR_SKELETON_JOINT_POINTS") as THREE.Points;
    const originalAttribute = points.geometry.getAttribute("position");
    overlay.update(skeleton([[2, 0, 0], [2, 2, 0]], [-1, 0]));
    expect(points.geometry.getAttribute("position")).toBe(originalAttribute);
    expect(Array.from(points.geometry.getAttribute("position").array)).toEqual([2, 0, 0, 2, 2, 0]);
    overlay.dispose();
  });

  it("rejects topology changes so fixed GPU buffers cannot be misapplied", () => {
    const overlay = new MhrSkeletonOverlay(skeleton([[0, 0, 0], [0, 1, 0]], [-1, 0]));
    expect(() => overlay.update(skeleton([[0, 0, 0], [0, 1, 0]], [1, -1])))
      .toThrow(/topology changed/);
    overlay.dispose();
  });

  it("rejects invalid hierarchy and use after disposal", () => {
    expect(() => new MhrSkeletonOverlay(skeleton([[0, 0, 0], [0, 1, 0], [0, 2, 0]], [-1, 2, 1])))
      .toThrow(/cycle/);
    const overlay = new MhrSkeletonOverlay(skeleton([[0, 0, 0]], [-1]));
    overlay.dispose();
    expect(() => overlay.update(skeleton([[0, 0, 0]], [-1]))).toThrow(/disposed/);
  });
});
