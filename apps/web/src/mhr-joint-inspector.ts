import type { MhrRigMetadata } from "./mhr-rig-metadata";
import {
  buildMhrJointPoseInfluenceIndex,
  type MhrJointPoseInfluence,
  type MhrPoseParameter
} from "./mhr-pose-influence";

export type MhrJointInspection = {
  index: number;
  name: string;
  parent: string | null;
  children: string[];
  depth: number;
  subtree_joint_count: number;
  ancestors: string[];
  descendants: string[];
  pose_parameter_influences: MhrJointPoseInfluence[];
};

/**
 * Build a structural inspection view from verified MHR rig and parameter data.
 * Names remain upstream rig identifiers; this does not infer anatomy.
 */
export function buildMhrJointInspection(
  rig: MhrRigMetadata,
  parameters: MhrPoseParameter[]
): MhrJointInspection[] {
  const influenceIndex = buildMhrJointPoseInfluenceIndex(parameters);
  const joints = rig.rig_joints;
  const descendantsByIndex: number[][] = joints.map(() => []);

  for (const joint of joints) {
    const pending = [...joint.child_indices];
    const descendants: number[] = [];
    while (pending.length > 0) {
      const current = pending.shift()!;
      descendants.push(current);
      pending.push(...joints[current].child_indices);
    }
    descendantsByIndex[joint.index] = descendants;
  }

  return joints.map((joint) => {
    const ancestors: string[] = [];
    let parentIndex = joint.parent_index;
    while (parentIndex >= 0) {
      ancestors.unshift(joints[parentIndex].name);
      parentIndex = joints[parentIndex].parent_index;
    }
    return {
      index: joint.index,
      name: joint.name,
      parent: joint.parent_index >= 0 ? joints[joint.parent_index].name : null,
      children: joint.child_indices.map((index) => joints[index].name),
      depth: joint.depth,
      subtree_joint_count: joint.subtree_joint_count,
      ancestors,
      descendants: descendantsByIndex[joint.index].map((index) => joints[index].name),
      pose_parameter_influences: influenceIndex.get(joint.name) ?? []
    };
  });
}
