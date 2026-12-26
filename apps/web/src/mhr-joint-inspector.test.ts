import { describe, expect, it } from "vitest";
import { validateMhrRigMetadata } from "./mhr-rig-metadata";
import { validateMhrPoseInfluenceMetadata } from "./mhr-pose-influence";
import { buildMhrJointInspection } from "./mhr-joint-inspector";

function rig() {
  const parents = [-1, 2, 0, 2, 1, 4, 0, 6, 6, 8, 8, 10, 10, 12, 12, 14, 14, 16, 16, 18, 18, 20, 20, 22, 22, 24, 24, 26, 26, 28, 28, 30, 30, 32, 32, 34, 34, 36, 36, 38, 38, 40, 40, 42, 42, 44, 44, 46, 46, 48, 48, 50, 50, 52, 52, 54, 54, 56, 56, 58, 58, 60, 60, 62, 62, 64, 64, 66, 66, 68, 68, 70, 70, 72, 72, 74, 74, 76, 76, 78, 78, 80, 80, 82, 82, 84, 84, 86, 86, 88, 88, 90, 90, 92, 92, 94, 94, 96, 96, 98, 98, 100, 100, 102, 102, 104, 104, 106, 106, 108, 108, 110, 110, 112, 112, 114, 114, 116, 116, 118, 118, 120, 120, 122, 122, 124, 124, 126, 126];
  const children = parents.map(() => [] as number[]);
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
    if (parents[index] >= 0) subtree[parents[index]] += subtree[index];
  }
  return validateMhrRigMetadata({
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
  });
}

function parameters() {
  const raw = Array.from({ length: 204 }, (_, index) => ({
    index,
    name: `pose_${index}`,
    label: `姿态参数 ${index}`,
    category: "body",
    min: null as number | null,
    max: null as number | null,
    bounded: false,
    value: 0,
    joints: [index === 0 ? "joint_0" : index === 1 ? "joint_2" : "joint_126"],
    joint_influences: [{
      joint: index === 0 ? "joint_0" : index === 1 ? "joint_2" : "joint_126",
      channels: [{ channel: "rotation_euler_x", coefficient: 0.5 }]
    }]
  }));
  return validateMhrPoseInfluenceMetadata(raw, rig());
}

describe("buildMhrJointInspection", () => {
  it("provides parent, child, ancestor, and descendant relationships", () => {
    const result = buildMhrJointInspection(rig(), parameters());
    expect(result).toHaveLength(127);
    expect(result[0]).toMatchObject({
      name: "joint_0",
      parent: null,
      children: ["joint_2", "joint_6"],
      ancestors: [],
      depth: 0,
      subtree_joint_count: 127
    });
    expect(result[2]).toMatchObject({
      name: "joint_2",
      parent: "joint_0",
      children: ["joint_1", "joint_3"],
      ancestors: ["joint_0"],
      depth: 1
    });
    expect(result[1].ancestors).toEqual(["joint_0", "joint_2"]);
    expect(result[1].descendants).toEqual(["joint_4", "joint_5"]);
  });

  it("attaches parameter influence evidence to each joint without inventing anatomy", () => {
    const result = buildMhrJointInspection(rig(), parameters());
    expect(result[0].pose_parameter_influences[0]).toMatchObject({
      parameter_index: 0,
      parameter_name: "pose_0",
      category: "body",
      channels: [{ channel: "rotation_euler_x", coefficient: 0.5 }]
    });
    expect(result[126].pose_parameter_influences).toHaveLength(202);
    expect(result[1].pose_parameter_influences).toEqual([]);
  });

  it("returns a stable rig-index order and keeps leaf nodes inspectable", () => {
    const result = buildMhrJointInspection(rig(), parameters());
    expect(result.map((joint) => joint.index)).toEqual(Array.from({ length: 127 }, (_, index) => index));
    expect(result[126].children).toEqual([]);
    expect(result[126].descendants).toEqual([]);
    expect(result[126].ancestors[0]).toBe("joint_0");
  });
});
