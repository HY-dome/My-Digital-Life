import { describe, expect, it } from "vitest";
import { analyzeRigStructure, restRotationDifference } from "./rig-structure-analysis";
import type { RigSkeleton } from "./rig-retargeter";

const joint = (name: string, parentIndex: number, position: [number, number, number]) => ({
  name, parentIndex, position, quaternion: [0, 0, 0, 1] as [number, number, number, number],
  scale: [1, 1, 1] as [number, number, number]
});
const rig = (...joints: RigSkeleton["joints"]): RigSkeleton => ({ joints });

describe("analyzeRigStructure", () => {
  it("validates mapped parent hierarchy and reports segment length ratios", () => {
    const source = rig(
      joint("root", -1, [0, 0, 0]),
      joint("upperArm", 0, [0, 1, 0]),
      joint("forearm", 1, [0, 0.5, 0])
    );
    const target = rig(
      joint("pelvis", -1, [0, 0, 0]),
      joint("arm", 0, [0, 2, 0]),
      joint("lowerArm", 1, [0, 1, 0])
    );
    const result = analyzeRigStructure(source, target, [
      { source: "root", target: "pelvis" },
      { source: "upperArm", target: "arm" },
      { source: "forearm", target: "lowerArm" }
    ]);
    expect(result.hierarchy.every((item) => item.compatible)).toBe(true);
    expect(result.boneLengths.map((item) => item.targetToSourceRatio)).toEqual([2, 2]);
    expect(result.compatible).toBe(true);
  });

  it("flags parent hierarchy mismatch and reports unmapped joints", () => {
    const source = rig(
      joint("root", -1, [0, 0, 0]),
      joint("arm", 0, [0, 1, 0]),
      joint("hand", 1, [0, 0.5, 0])
    );
    expect(() => analyzeRigStructure(cycle, source, [])).toThrow(/cycle/);
    const target = rig(
      joint("root2", -1, [0, 0, 0]),
      joint("arm2", 0, [0, 1, 0]),
      joint("hand2", 0, [0, 0.5, 0]),
      joint("finger", 2, [0, 0.2, 0])
    );
    const result = analyzeRigStructure(source, target, [
      { source: "root", target: "root2" },
      { source: "arm", target: "arm2" },
      { source: "hand", target: "hand2" }
    ]);
    expect(result.hierarchy[2].compatible).toBe(false);
    expect(result.unmappedTarget).toEqual(["finger"]);
    expect(result.unmappedSource).toEqual([]);
    expect(result.compatible).toBe(false);
  });

  it("rejects extreme bone-length ratios and zero-length segments", () => {
    const source = rig(joint("root", -1, [0, 0, 0]), joint("arm", 0, [0, 1, 0]));
    const target = rig(joint("root2", -1, [0, 0, 0]), joint("arm2", 0, [0, 10, 0]));
    const result = analyzeRigStructure(source, target, [
      { source: "root", target: "root2" }, { source: "arm", target: "arm2" }
    ]);
    expect(result.boneLengths[0].accepted).toBe(false);
    expect(result.compatible).toBe(false);

    const zero = rig(joint("root2", -1, [0, 0, 0]), joint("arm2", 0, [0, 0, 0]));
    expect(analyzeRigStructure(source, zero, [
      { source: "root", target: "root2" }, { source: "arm", target: "arm2" }
    ]).boneLengths[0].accepted).toBe(false);
  });

  it("rejects duplicate pairs and malformed hierarchies", () => {
    const source = rig(joint("root", -1, [0, 0, 0]), joint("arm", 0, [0, 1, 0]));
    expect(() => analyzeRigStructure(source, source, [
      { source: "root", target: "root" }, { source: "root", target: "arm" }
    ])).toThrow(/one-to-one/);
    const cycle = rig(
      joint("root", -1, [0, 0, 0]),
      joint("arm", 2, [0, 1, 0]),
      joint("hand", 1, [0, 0.5, 0])
    );
    expect(() => analyzeRigStructure(cycle, source, [])).toThrow(/cycle/);
  });
});

describe("restRotationDifference", () => {
  it("returns zero for equivalent quaternion signs and pi/2 for a quarter turn", () => {
    expect(restRotationDifference([0, 0, 0, 1], [0, 0, 0, -1])).toBeCloseTo(0);
    expect(restRotationDifference([0, 0, 0, 1], [0, 0, Math.SQRT1_2, Math.SQRT1_2]))
      .toBeCloseTo(Math.PI / 2);
  });

  it("rejects invalid quaternions", () => {
    expect(() => restRotationDifference([0, 0, 0, 0], [0, 0, 0, 1])).toThrow(/finite, non-zero/);
  });
});
