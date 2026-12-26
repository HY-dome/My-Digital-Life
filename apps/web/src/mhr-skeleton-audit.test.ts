import { describe, expect, it } from "vitest";
import { auditMhrSkeleton } from "./mhr-skeleton-audit";
import type { MhrGlobalSkeleton } from "./mhr-skeleton-transforms";

const I: [number, number, number, number] = [0, 0, 0, 1];
const makeSkeleton = (parents: number[]): MhrGlobalSkeleton => ({
  space: "global", coordinate_units: "meters", quaternion_order: "xyzw",
  scale_semantics: "uniform_multiplicative", joint_count: parents.length,
  joints: parents.map((parent_index, index) => ({
    index, name: `joint_${index}`, parent_index,
    global_position_m: [0, index * 0.01, 0],
    global_rotation_xyzw: I,
    global_scale: 1
  }))
});

describe("auditMhrSkeleton", () => {
  it("summarizes hierarchy depth, leaves and branching independent of array order", () => {
    const report = auditMhrSkeleton(makeSkeleton([1, -1, 1, 0, 2, 2]));
    expect(report).toEqual({
      jointCount: 6,
      rootName: "joint_1",
      maxDepth: 3,
      leafCount: 3,
      branchCount: 2,
      maxChildren: 2,
      depthHistogram: { 0: 1, 1: 2, 2: 2, 3: 1 }
    });
  });

  it("summarizes a 127-joint linear hierarchy", () => {
    const parents = Array.from({ length: 127 }, (_, index) => index === 126 ? -1 : index + 1);
    const report = auditMhrSkeleton(makeSkeleton(parents));
    expect(report.jointCount).toBe(127);
    expect(report.rootName).toBe("joint_126");
    expect(report.maxDepth).toBe(126);
    expect(report.leafCount).toBe(1);
    expect(report.branchCount).toBe(0);
  });

  it("rejects invalid hierarchy rather than presenting a misleading report", () => {
    expect(() => auditMhrSkeleton(makeSkeleton([-1, 0, 1]).map as never)).toThrow();
    const invalid = makeSkeleton([-1, 2, 1]);
    expect(() => auditMhrSkeleton(invalid)).toThrow(/cycle/);
  });
});
