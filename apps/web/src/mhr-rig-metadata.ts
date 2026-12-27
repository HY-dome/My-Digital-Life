export type MhrRigJointMetadata = {
  index: number;
  name: string;
  parent_index: number;
  parent_name: string | null;
  child_indices: number[];
  child_count: number;
  is_leaf: boolean;
  depth: number;
  subtree_joint_count: number;
};

export type MhrRigMetadata = {
  rig_skeleton_available: true;
  rig_joint_count: 127;
  rig_joints: MhrRigJointMetadata[];
};

function record(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function sameIndices(actual: unknown[], expected: number[]): boolean {
  if (actual.length !== expected.length) return false;
  for (let index = 0; index < expected.length; index += 1) {
    if (!Number.isInteger(actual[index]) || actual[index] !== expected[index]) return false;
  }
  return true;
}

/** Validate the exact MHR rig tree without assigning anatomical meanings. */
export function validateMhrRigMetadata(value: unknown): MhrRigMetadata {
  if (!record(value) || value.rig_skeleton_available !== true ||
      value.rig_joint_count !== 127 || !Array.isArray(value.rig_joints) ||
      value.rig_joints.length !== 127) {
    throw new Error("MHR runtime returned unavailable or invalid 127-joint rig metadata");
  }

  const joints: MhrRigJointMetadata[] = [];
  const names = new Set<string>();
  const children: number[][] = Array.from({ length: 127 }, () => []);
  const roots: number[] = [];

  for (let index = 0; index < 127; index += 1) {
    const raw = value.rig_joints[index];
    if (!record(raw) || raw.index !== index || typeof raw.name !== "string" ||
        raw.name.trim().length === 0 || names.has(raw.name) ||
        !Number.isInteger(raw.parent_index) ||
        (raw.parent_index as number) < -1 || (raw.parent_index as number) >= 127 ||
        raw.parent_index === index || !Array.isArray(raw.child_indices) ||
        !Number.isInteger(raw.child_count) || typeof raw.is_leaf !== "boolean" ||
        !Number.isInteger(raw.depth) || !Number.isInteger(raw.subtree_joint_count)) {
      throw new Error(`MHR runtime returned invalid rig joint metadata at index ${index}`);
    }
    names.add(raw.name);
    const parent = raw.parent_index as number;
    if (parent === -1) roots.push(index);
    else children[parent].push(index);
    joints.push(raw as unknown as MhrRigJointMetadata);
  }

  if (roots.length !== 1) throw new Error("MHR rig metadata must contain exactly one root");
  const root = roots[0];
  const depth = Array(127).fill(-1) as number[];
  const queue = [root];
  depth[root] = 0;
  for (let cursor = 0; cursor < queue.length; cursor += 1) {
    const parent = queue[cursor];
    for (const child of children[parent]) {
      if (depth[child] !== -1) throw new Error("MHR rig metadata contains a cycle");
      depth[child] = depth[parent] + 1;
      queue.push(child);
    }
  }
  if (queue.length !== 127) throw new Error("MHR rig metadata is disconnected from its root");

  const subtree = Array(127).fill(1) as number[];
  for (const index of [...queue].reverse()) {
    const parent = joints[index].parent_index;
    if (parent >= 0) subtree[parent] += subtree[index];
  }

  for (let index = 0; index < 127; index += 1) {
    const joint = joints[index];
    const expectedChildren = children[index];
    if (joint.parent_name !== (joint.parent_index >= 0 ? joints[joint.parent_index].name : null) ||
        !sameIndices(joint.child_indices, expectedChildren) ||
        joint.child_count !== expectedChildren.length ||
        joint.is_leaf !== (expectedChildren.length === 0) ||
        joint.depth !== depth[index] || joint.subtree_joint_count !== subtree[index]) {
      throw new Error(`MHR runtime returned inconsistent rig topology at joint ${index}`);
    }
  }

  return {
    rig_skeleton_available: true,
    rig_joint_count: 127,
    rig_joints: joints
  };
}
