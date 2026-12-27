import { describe, expect, it } from "vitest";
import { validateMhrRigMetadata } from "./mhr-rig-metadata";
import { buildMhrJointPoseInfluenceIndex, validateMhrPoseInfluenceMetadata } from "./mhr-pose-influence";

function rig() {
  return validateMhrRigMetadata({
    rig_skeleton_available: true,
    rig_joint_count: 127,
    rig_joints: Array.from({ length: 127 }, (_, index) => ({
      index,
      name: `joint_${index}`,
      parent_index: index === 0 ? -1 : 0,
      parent_name: index === 0 ? null : "joint_0",
      child_indices: index === 0 ? Array.from({ length: 126 }, (_, child) => child + 1) : [],
      child_count: index === 0 ? 126 : 0,
      is_leaf: index !== 0,
      depth: index === 0 ? 0 : 1,
      subtree_joint_count: index === 0 ? 127 : 1
    }))
  });
}

function poses() {
  return Array.from({ length: 204 }, (_, index) => ({
    index,
    name: `pose_${index}`,
    label: `姿态参数 ${index}`,
    category: "body",
    min: null,
    max: null,
    bounded: false,
    value: 0,
    joints: ["joint_0"],
    joint_influences: [{
      joint: "joint_0",
      channels: [{ channel: "translation_x", coefficient: 0.25 }]
    }]
  }));
}

describe("validateMhrPoseInfluenceMetadata", () => {
  it("accepts 204 parameters with valid asset-derived rig channel influences", () => {
    const result = validateMhrPoseInfluenceMetadata(poses(), rig());
    expect(result).toHaveLength(204);
    expect(result[0].joint_influences[0].channels[0]).toEqual({
      channel: "translation_x",
      coefficient: 0.25
    });
  });

  it("builds a deterministic reverse index from joints to influencing parameters", () => {
    const parameters = validateMhrPoseInfluenceMetadata(poses(), rig());
    const index = buildMhrJointPoseInfluenceIndex(parameters);
    expect(index.size).toBe(1);
    expect(index.get("joint_0")).toHaveLength(204);
    expect(index.get("joint_0")?.[0]).toEqual({
      parameter_index: 0,
      parameter_name: "pose_0",
      category: "body",
      channels: [{ channel: "translation_x", coefficient: 0.25 }]
    });
    expect(index.has("joint_1")).toBe(false);
  });

  it("rejects missing, reordered, or duplicate parameters", () => {
    expect(() => validateMhrPoseInfluenceMetadata(poses().slice(0, 203), rig()))
      .toThrow(/exactly 204/);
    const reordered = poses();
    [reordered[0], reordered[1]] = [reordered[1], reordered[0]];
    expect(() => validateMhrPoseInfluenceMetadata(reordered, rig())).toThrow(/index 0/);
    const duplicate = poses();
    duplicate[1].name = duplicate[0].name;
    expect(() => validateMhrPoseInfluenceMetadata(duplicate, rig())).toThrow(/invalid pose parameter/);
  });

  it("rejects unknown joints and mismatched influence ordering", () => {
    const unknown = poses();
    unknown[0].joints = ["not_a_rig_joint"];
    unknown[0].joint_influences[0].joint = "not_a_rig_joint";
    expect(() => validateMhrPoseInfluenceMetadata(unknown, rig())).toThrow(/unknown or duplicate rig joint/);
    const mismatch = poses();
    mismatch[0].joint_influences[0].joint = "joint_1";
    expect(() => validateMhrPoseInfluenceMetadata(mismatch, rig())).toThrow(/invalid joint influence/);
  });

  it("rejects unknown, duplicate, zero, and non-finite transform channels", () => {
    const unknown = poses();
    unknown[0].joint_influences[0].channels[0].channel = "muscle_force";
    expect(() => validateMhrPoseInfluenceMetadata(unknown, rig())).toThrow(/invalid transform channel/);
    const zero = poses();
    zero[0].joint_influences[0].channels[0].coefficient = 0;
    expect(() => validateMhrPoseInfluenceMetadata(zero, rig())).toThrow(/invalid transform channel/);
    const duplicate = poses();
    duplicate[0].joint_influences[0].channels.push({ channel: "translation_x", coefficient: 1 });
    expect(() => validateMhrPoseInfluenceMetadata(duplicate, rig())).toThrow(/invalid transform channel/);
    const infinite = poses();
    infinite[0].joint_influences[0].channels[0].coefficient = Infinity;
    expect(() => validateMhrPoseInfluenceMetadata(infinite, rig())).toThrow(/invalid transform channel/);
  });

  it("rejects sparse influence arrays and malformed parameter ranges", () => {
    const sparse = poses();
    const values = [] as typeof sparse[0]["joint_influences"];
    values.length = 1;
    sparse[0].joint_influences = values;
    expect(() => validateMhrPoseInfluenceMetadata(sparse, rig())).toThrow(/invalid joint influence/);
    const range = poses();
    const malformedRange = range[0] as { bounded: boolean; min: number | null; max: number | null };
    malformedRange.bounded = true;
    malformedRange.min = 2;
    malformedRange.max = 1;
    expect(() => validateMhrPoseInfluenceMetadata(range, rig())).toThrow(/invalid pose parameter range/);
  });
});
