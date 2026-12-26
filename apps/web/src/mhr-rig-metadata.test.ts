import { describe, expect, it } from "vitest";
import { validateMhrRigMetadata } from "./mhr-rig-metadata";

function metadata() {
  const parents = [-1, ...Array(126).fill(0)];
  parents[2] = 1;
  const children = Array.from({ length: 127 }, () => [] as number[]);
  parents.forEach((parent, index) => {
    if (parent >= 0) children[parent].push(index);
  });
  const depth = Array(127).fill(0) as number[];
  const queue = [0];
  for (let cursor = 0; cursor < queue.length; cursor += 1) {
    const parent = queue[cursor];
    for (const child of children[parent]) {
      depth[child] = depth[parent] + 1;
      queue.push(child);
    }
  }
  const subtree = Array(127).fill(1) as number[];
  for (const index of [...queue].reverse()) {
    const parent = parents[index];
    if (parent >= 0) subtree[parent] += subtree[index];
  }
  return {
    rig_skeleton_available: true,
    rig_joint_count: 127,
    rig_joints: parents.map((parent, index) => ({
      index,
      name: `joint_${index}`,
      parent_index: parent,
      parent_name: parent >= 0 ? `joint_${parent}` : null,
      child_indices: children[index],
      child_count: children[index].length,
      is_leaf: children[index].length === 0,
      depth: depth[index],
      subtree_joint_count: subtree[index]
    }))
  };
}

describe("validateMhrRigMetadata", () => {
  it("accepts an internally consistent 127-joint hierarchy", () => {
    const result = validateMhrRigMetadata(metadata());
    expect(result.rig_joint_count).toBe(127);
    expect(result.rig_joints[0].subtree_joint_count).toBe(127);
    expect(result.rig_joints[1].depth).toBe(1);
    expect(result.rig_joints[1].child_indices).toEqual([2]);
    expect(result.rig_joints[1].subtree_joint_count).toBe(2);
    expect(result.rig_joints[2].is_leaf).toBe(true);
  });

  it("rejects disconnected or cyclic hierarchies", () => {
    const value = metadata();
    value.rig_joints[1].parent_index = 2;
    value.rig_joints[2].parent_index = 1;
    expect(() => validateMhrRigMetadata(value)).toThrow(/root|cycle|disconnected/i);
  });

  it("rejects inconsistent child lists and subtree counts", () => {
    const value = metadata();
    value.rig_joints[0].subtree_joint_count = 126;
    expect(() => validateMhrRigMetadata(value)).toThrow(/inconsistent rig topology/);
  });

  it("rejects whitespace-only joint names", () => {\n    const value = metadata();\n    value.rig_joints[7].name = "   ";\n    expect(() => validateMhrRigMetadata(value)).toThrow(/invalid rig joint metadata/);\n  });\n\n  it("rejects duplicate names and invalid parent indices", () => {
    const duplicate = metadata();
    duplicate.rig_joints[1].name = duplicate.rig_joints[0].name;
    expect(() => validateMhrRigMetadata(duplicate)).toThrow(/invalid rig joint metadata/);
    const invalidParent = metadata();
    invalidParent.rig_joints[4].parent_index = 127;
    expect(() => validateMhrRigMetadata(invalidParent)).toThrow(/invalid rig joint metadata/);
  });

  it("rejects sparse child-index arrays", () => {
    const value = metadata();
    const sparse = [] as number[];
    sparse.length = value.rig_joints[0].child_indices.length;
    value.rig_joints[0].child_indices = sparse;
    expect(() => validateMhrRigMetadata(value)).toThrow(/inconsistent rig topology/);
  });

  it("rejects metadata that attempts to omit the asset-derived hierarchy", () => {
    expect(() => validateMhrRigMetadata({
      rig_skeleton_available: false,
      rig_joint_count: 0,
      rig_joints: []
    })).toThrow(/unavailable or invalid/);
  });
});
