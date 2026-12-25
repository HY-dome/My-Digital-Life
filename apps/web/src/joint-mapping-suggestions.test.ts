import { describe, expect, it } from "vitest";
import { suggestJointMappings } from "./joint-mapping-suggestions";
import type { RigSkeleton } from "./rig-retargeter";

const rig = (...names: string[]): RigSkeleton => ({
  joints: names.map((name, index) => ({
    name, parentIndex: index === 0 ? -1 : 0,
    position: [0, 0, 0], quaternion: [0, 0, 0, 1], scale: [1, 1, 1]
  }))
});

describe("suggestJointMappings", () => {
  it("suggests normalized exact names with high confidence", () => {
    const result = suggestJointMappings(rig("mixamorig:Hips"), rig("hips"));
    expect(result).toEqual([{
      source: "mixamorig:Hips",
      target: "hips",
      confidence: "high",
      score: 1,
      reason: "normalized-name"
    }]);
  });

  it("suggests known anatomical naming aliases for manual review", () => {
    const result = suggestJointMappings(
      rig("pelvis", "upper_arm_L"),
      rig("hips", "LeftArm")
    );
    expect(result.map((item) => [item.source, item.target, item.confidence])).toEqual([
      ["pelvis", "hips", "review"],
      ["upper_arm_L", "LeftArm", "review"]
    ]);
  });

  it("does not suggest a left joint for a right joint", () => {
    expect(suggestJointMappings(rig("LeftHand"), rig("RightHand"))).toEqual([]);
  });

  it("returns multiple candidates without silently selecting a mapping", () => {
    const result = suggestJointMappings(
      rig("spine"),
      rig("Spine", "Spine1", "Spine2"),
      { limitPerSource: 3 }
    );
    expect(result).toHaveLength(3);
    expect(result.every((item) => item.source === "spine")).toBe(true);
    expect(result.some((item) => item.reason === "normalized-name")).toBe(true);
  });

  it("supports caller-provided naming aliases", () => {
    const result = suggestJointMappings(
      rig("jaw"),
      rig("mandible"),
      { aliases: { jaw: ["mandible"] } }
    );
    expect(result[0]).toMatchObject({
      source: "jaw", target: "mandible", confidence: "review", reason: "known-alias"
    });
  });

  it("rejects duplicate names and invalid candidate limits", () => {
    expect(() => suggestJointMappings(rig("arm", "arm"), rig("arm"))).toThrow(/duplicate/);
    expect(() => suggestJointMappings(rig("arm"), rig("arm"), { limitPerSource: 0 })).toThrow(/limitPerSource/);
  });
});
