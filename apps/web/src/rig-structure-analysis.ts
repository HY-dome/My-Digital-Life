import * as THREE from "three";
import type { RigSkeleton } from "./rig-retargeter";

export type ExplicitJointPair = { source: string; target: string };

export type HierarchyCheck = {
  source: string;
  target: string;
  sourceParent: string | null;
  targetParent: string | null;
  compatible: boolean;
};

export type BoneLengthCheck = {
  source: string;
  target: string;
  sourceLength: number;
  targetLength: number;
  targetToSourceRatio: number;
  accepted: boolean;
};

export type RigStructureReport = {
  hierarchy: HierarchyCheck[];
  boneLengths: BoneLengthCheck[];
  unmappedSource: string[];
  unmappedTarget: string[];
  compatible: boolean;
};

function indexRig(skeleton: RigSkeleton, label: string): Map<string, number> {
  if (!skeleton || !Array.isArray(skeleton.joints) || skeleton.joints.length === 0) {
    throw new Error(`${label} skeleton must contain joints`);
  }
  const indices = new Map<string, number>();
  let roots = 0;
  skeleton.joints.forEach((joint, index) => {
    if (!joint || typeof joint.name !== "string" || !joint.name.trim() || indices.has(joint.name)) {
      throw new Error(`${label} skeleton has invalid or duplicate joint names`);
    }
    if (!Number.isInteger(joint.parentIndex) || joint.parentIndex < -1 ||
        joint.parentIndex >= skeleton.joints.length || joint.parentIndex === index) {
      throw new Error(`${label} skeleton has invalid parent index for ${joint.name}`);
    }
    if (joint.parentIndex === -1) roots++;
    if (!Array.isArray(joint.position) || joint.position.length !== 3 ||
        !joint.position.every(Number.isFinite) ||
        !Array.isArray(joint.quaternion) || joint.quaternion.length !== 4 ||
        !joint.quaternion.every(Number.isFinite) || Math.hypot(...joint.quaternion) < 1e-8 ||
        !Array.isArray(joint.scale) || joint.scale.length !== 3 ||
        !joint.scale.every((v) => Number.isFinite(v) && v > 0)) {
      throw new Error(`${label} skeleton has invalid transform for ${joint.name}`);
    }
    indices.set(joint.name, index);
  });
  if (roots !== 1) throw new Error(`${label} skeleton must have exactly one root`);

  const state = new Array(skeleton.joints.length).fill(0);
  const visit = (i: number): void => {
    if (state[i] === 1) throw new Error(`${label} skeleton hierarchy contains a cycle`);
    if (state[i] === 2) return;
    state[i] = 1;
    const parent = skeleton.joints[i].parentIndex;
    if (parent !== -1) visit(parent);
    state[i] = 2;
  };
  skeleton.joints.forEach((_, i) => visit(i));
  return indices;
}

function parentName(skeleton: RigSkeleton, index: number): string | null {
  const parent = skeleton.joints[index].parentIndex;
  return parent === -1 ? null : skeleton.joints[parent].name;
}

/**
 * Compares explicitly paired joints and local parent-child segment lengths.
 * Length ratios are diagnostics, not automatic translation-scale prescriptions.
 */
export function analyzeRigStructure(
  source: RigSkeleton,
  target: RigSkeleton,
  mappings: ExplicitJointPair[],
  options: { minLengthRatio?: number; maxLengthRatio?: number } = {}
): RigStructureReport {
  const sourceIndices = indexRig(source, "Source");
  const targetIndices = indexRig(target, "Target");
  const minRatio = options.minLengthRatio ?? 0.25;
  const maxRatio = options.maxLengthRatio ?? 4;
  if (!Number.isFinite(minRatio) || !Number.isFinite(maxRatio) ||
      minRatio <= 0 || maxRatio < minRatio) {
    throw new Error("Bone length ratio bounds must be positive and ordered");
  }
  if (!Array.isArray(mappings)) throw new Error("Explicit joint mappings are required");

  const sourceToTarget = new Map<string, string>();
  const mappedTargets = new Set<string>();
  for (const pair of mappings) {
    if (!pair || typeof pair.source !== "string" || typeof pair.target !== "string" ||
        !sourceIndices.has(pair.source) || !targetIndices.has(pair.target)) {
      throw new Error("A mapping references an unknown source or target joint");
    }
    if (sourceToTarget.has(pair.source) || mappedTargets.has(pair.target)) {
      throw new Error("Structure mappings must be one-to-one");
    }
    sourceToTarget.set(pair.source, pair.target);
    mappedTargets.add(pair.target);
  }

  const hierarchy: HierarchyCheck[] = mappings.map(({ source: sourceName, target: targetName }) => {
    const sourceIndex = sourceIndices.get(sourceName)!;
    const targetIndex = targetIndices.get(targetName)!;
    const sourceParent = parentName(source, sourceIndex);
    const targetParent = parentName(target, targetIndex);
    const expectedTargetParent = sourceParent === null ? null : sourceToTarget.get(sourceParent) ?? null;
    return {
      source: sourceName,
      target: targetName,
      sourceParent,
      targetParent,
      compatible: sourceParent === null
        ? targetParent === null
        : expectedTargetParent !== null && expectedTargetParent === targetParent
    };
  });

  const boneLengths: BoneLengthCheck[] = mappings.flatMap(({ source: sourceName, target: targetName }) => {
    const sourceIndex = sourceIndices.get(sourceName)!;
    const targetIndex = targetIndices.get(targetName)!;
    if (source.joints[sourceIndex].parentIndex === -1 ||
        target.joints[targetIndex].parentIndex === -1) return [];
    const sourceLength = new THREE.Vector3(...source.joints[sourceIndex].position).length();
    const targetLength = new THREE.Vector3(...target.joints[targetIndex].position).length();
    if (sourceLength < 1e-8 || targetLength < 1e-8) {
      return [{
        source: sourceName, target: targetName, sourceLength, targetLength,
        targetToSourceRatio: Number.NaN, accepted: false
      }];
    }
    const ratio = targetLength / sourceLength;
    return [{
      source: sourceName, target: targetName, sourceLength, targetLength,
      targetToSourceRatio: ratio,
      accepted: Number.isFinite(ratio) && ratio >= minRatio && ratio <= maxRatio
    }];
  });

  const unmappedSource = source.joints.map((joint) => joint.name)
    .filter((name) => !sourceToTarget.has(name));
  const unmappedTarget = target.joints.map((joint) => joint.name)
    .filter((name) => !mappedTargets.has(name));
  const compatible = hierarchy.every((item) => item.compatible) &&
    boneLengths.every((item) => item.accepted);
  return { hierarchy, boneLengths, unmappedSource, unmappedTarget, compatible };
}

/** Returns the angular difference between two local rest-pose rotations in radians. */
export function restRotationDifference(source: number[], target: number[]): number {
  if (!Array.isArray(source) || source.length !== 4 || !source.every(Number.isFinite) ||
      !Array.isArray(target) || target.length !== 4 || !target.every(Number.isFinite) ||
      Math.hypot(...source) < 1e-8 || Math.hypot(...target) < 1e-8) {
    throw new Error("Rest rotations must be finite, non-zero XYZW quaternions");
  }
  const a = new THREE.Quaternion(...source).normalize();
  const b = new THREE.Quaternion(...target).normalize();
  return 2 * Math.acos(Math.min(1, Math.abs(a.dot(b))));
}
