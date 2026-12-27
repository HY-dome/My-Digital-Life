import { mhrGlobalSkeletonToLocal, type MhrGlobalSkeleton } from "./mhr-skeleton-transforms";

export type MhrSkeletonAudit = {
  jointCount: number;
  rootName: string;
  maxDepth: number;
  leafCount: number;
  branchCount: number;
  maxChildren: number;
  depthHistogram: Record<number, number>;
};

/**
 * Produces a deterministic hierarchy summary for a validated MHR skeleton.
 * It audits structure only; it does not infer anatomical meaning from joint names.
 */
export function auditMhrSkeleton(skeleton: MhrGlobalSkeleton): MhrSkeletonAudit {
  mhrGlobalSkeletonToLocal(skeleton);
  const children = skeleton.joints.map(() => [] as number[]);
  let rootIndex = -1;
  skeleton.joints.forEach((joint, index) => {
    if (joint.parent_index === -1) rootIndex = index;
    else children[joint.parent_index].push(index);
  });

  const depthByIndex = new Array<number>(skeleton.joints.length).fill(-1);
  const depthOf = (index: number): number => {
    if (depthByIndex[index] >= 0) return depthByIndex[index];
    const parent = skeleton.joints[index].parent_index;
    depthByIndex[index] = parent === -1 ? 0 : depthOf(parent) + 1;
    return depthByIndex[index];
  };

  const depthHistogram: Record<number, number> = {};
  let maxDepth = 0;
  let leafCount = 0;
  let branchCount = 0;
  let maxChildren = 0;
  skeleton.joints.forEach((_, index) => {
    const depth = depthOf(index);
    depthHistogram[depth] = (depthHistogram[depth] ?? 0) + 1;
    maxDepth = Math.max(maxDepth, depth);
    const childCount = children[index].length;
    maxChildren = Math.max(maxChildren, childCount);
    if (childCount === 0) leafCount += 1;
    if (childCount > 1) branchCount += 1;
  });

  return {
    jointCount: skeleton.joint_count,
    rootName: skeleton.joints[rootIndex].name,
    maxDepth,
    leafCount,
    branchCount,
    maxChildren,
    depthHistogram
  };
}
