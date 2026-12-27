import * as THREE from "three";

export type RigJointTransform = {
  name: string;
  parentIndex: number;
  position: [number, number, number];
  quaternion: [number, number, number, number];
  scale: [number, number, number];
};

export type RigSkeleton = { joints: RigJointTransform[] };

export type RigJointMapping = {
  source: string;
  target: string;
  /** Explicit multiplier applied to source local translation displacement. */
  translationScale: number;
  /** Most joints should be false; enable only where local translation is meaningful. */
  allowTranslation: boolean;
};

export type RigRetargetConfig = {
  sourceRest: RigSkeleton;
  sourceCurrent: RigSkeleton;
  targetRest: RigSkeleton;
  /** Rotation mapping from source local basis into target local basis. XYZW. */
  sourceToTargetBasis: [number, number, number, number];
  mappings: RigJointMapping[];
};

export type RetargetedJoint = {
  name: string;
  parentIndex: number;
  position: [number, number, number];
  quaternion: [number, number, number, number];
  scale: [number, number, number];
};

const finiteTuple = (v: number[], n: number): boolean =>
  Array.isArray(v) && v.length === n && v.every(Number.isFinite);

function validateSkeleton(skeleton: RigSkeleton, label: string): Map<string, number> {
  if (!skeleton || !Array.isArray(skeleton.joints) || skeleton.joints.length === 0) {
    throw new Error(`${label} skeleton must contain joints`);
  }
  const names = new Map<string, number>();
  let roots = 0;
  skeleton.joints.forEach((joint, index) => {
    if (!joint || typeof joint.name !== "string" || !joint.name.trim() || names.has(joint.name)) {
      throw new Error(`${label} skeleton has an invalid or duplicate joint name at ${index}`);
    }
    names.set(joint.name, index);
    if (!Number.isInteger(joint.parentIndex) || joint.parentIndex < -1 ||
        joint.parentIndex >= skeleton.joints.length || joint.parentIndex === index) {
      throw new Error(`${label} skeleton has an invalid parent for ${joint.name}`);
    }
    if (joint.parentIndex === -1) roots++;
    if (!finiteTuple(joint.position, 3) || !finiteTuple(joint.quaternion, 4) ||
        !finiteTuple(joint.scale, 3) || Math.hypot(...joint.quaternion) < 1e-8 ||
        joint.scale.some((value) => value <= 0)) {
      throw new Error(`${label} skeleton has an invalid transform for ${joint.name}`);
    }
  });
  if (roots !== 1) throw new Error(`${label} skeleton must have exactly one root`);

  const states = new Array(skeleton.joints.length).fill(0);
  const visit = (index: number): void => {
    if (states[index] === 1) throw new Error(`${label} skeleton hierarchy contains a cycle`);
    if (states[index] === 2) return;
    states[index] = 1;
    const parent = skeleton.joints[index].parentIndex;
    if (parent !== -1) visit(parent);
    states[index] = 2;
  };
  skeleton.joints.forEach((_, index) => visit(index));
  return names;
}

/**
 * Retargets local animation deltas from one explicitly described rig to another.
 * Unmapped target joints remain at target rest pose. This function does not infer
 * joint correspondence, estimate rest poses, or perform mesh/skin retargeting.
 *
 * Quaternion convention: XYZW, with local animated rotation represented as
 * restRotation * deltaRotation. sourceToTargetBasis conjugates that delta into
 * the target local coordinate basis. Translation is deliberately opt-in.
 */
export function buildRetargetPose(config: RigRetargetConfig): RetargetedJoint[] {
  if (!config || !Array.isArray(config.mappings)) {
    throw new Error("Retarget config must include an explicit mappings array");
  }
  const sourceRestNames = validateSkeleton(config.sourceRest, "Source rest");
  const sourceCurrentNames = validateSkeleton(config.sourceCurrent, "Source current");
  const targetNames = validateSkeleton(config.targetRest, "Target rest");

  if (!finiteTuple(config.sourceToTargetBasis, 4) ||
      Math.hypot(...config.sourceToTargetBasis) < 1e-8) {
    throw new Error("Source-to-target basis must be a finite, non-zero quaternion");
  }
  if (config.sourceRest.joints.length !== config.sourceCurrent.joints.length) {
    throw new Error("Source current skeleton does not match source rest topology");
  }
  config.sourceRest.joints.forEach((rest, index) => {
    const current = config.sourceCurrent.joints[index];
    if (!sourceCurrentNames.has(rest.name) || current.name !== rest.name ||
        current.parentIndex !== rest.parentIndex) {
      throw new Error("Source current skeleton does not match source rest joint identity or hierarchy");
    }
  });

  const basis = new THREE.Quaternion(...config.sourceToTargetBasis).normalize();
  const inverseBasis = basis.clone().invert();
  const sourceToTarget = new Map<number, { targetIndex: number; translationScale: number; allowTranslation: boolean }>();
  const mappedTargets = new Set<number>();

  for (const mapping of config.mappings) {
    if (!mapping || typeof mapping.source !== "string" || typeof mapping.target !== "string") {
      throw new Error("Each joint mapping must name a source and target joint");
    }
    const sourceIndex = sourceRestNames.get(mapping.source);
    const targetIndex = targetNames.get(mapping.target);
    if (sourceIndex === undefined) throw new Error(`Missing source joint mapping: ${mapping.source}`);
    if (targetIndex === undefined) throw new Error(`Missing target joint mapping: ${mapping.target}`);
    if (sourceToTarget.has(sourceIndex) || mappedTargets.has(targetIndex)) {
      throw new Error("Joint mappings must be one-to-one");
    }
    if (!Number.isFinite(mapping.translationScale) || mapping.translationScale < 0 ||
        typeof mapping.allowTranslation !== "boolean") {
      throw new Error(`Invalid translation policy for mapping ${mapping.source}`);
    }
    sourceToTarget.set(sourceIndex, {
      targetIndex,
      translationScale: mapping.translationScale,
      allowTranslation: mapping.allowTranslation
    });
    mappedTargets.add(targetIndex);
  }

  // Validate hierarchy after collecting the complete map, so map entry order is irrelevant.
  for (const mapping of config.mappings) {
    const sourceIndex = sourceRestNames.get(mapping.source)!;
    const targetIndex = targetNames.get(mapping.target)!;
    const sourceParent = config.sourceRest.joints[sourceIndex].parentIndex;
    const targetParent = config.targetRest.joints[targetIndex].parentIndex;
    const mappedParent = sourceParent === -1 ? undefined : sourceToTarget.get(sourceParent);
    if (sourceParent === -1 ? targetParent !== -1 :
        !mappedParent || mappedParent.targetIndex !== targetParent) {
      throw new Error(`Mapped parent hierarchy mismatch for ${mapping.source} -> ${mapping.target}`);
    }
  }

  const output: RetargetedJoint[] = config.targetRest.joints.map((joint) => ({
    name: joint.name,
    parentIndex: joint.parentIndex,
    position: [...joint.position] as [number, number, number],
    quaternion: new THREE.Quaternion(...joint.quaternion).normalize().toArray() as [number, number, number, number],
    scale: [...joint.scale] as [number, number, number]
  }));

  for (const [sourceIndex, policy] of sourceToTarget) {
    const sourceRest = config.sourceRest.joints[sourceIndex];
    const sourceCurrent = config.sourceCurrent.joints[sourceIndex];
    const targetRest = config.targetRest.joints[policy.targetIndex];
    const target = output[policy.targetIndex];

    const sourceRestRotation = new THREE.Quaternion(...sourceRest.quaternion).normalize();
    const sourceCurrentRotation = new THREE.Quaternion(...sourceCurrent.quaternion).normalize();
    const delta = sourceRestRotation.clone().invert().multiply(sourceCurrentRotation).normalize();
    const targetDelta = basis.clone().multiply(delta).multiply(inverseBasis).normalize();
    const targetRotation = new THREE.Quaternion(...targetRest.quaternion)
      .normalize().multiply(targetDelta).normalize();
    target.quaternion = targetRotation.toArray() as [number, number, number, number];

    if (policy.allowTranslation) {
      const displacement = new THREE.Vector3(...sourceCurrent.position)
        .sub(new THREE.Vector3(...sourceRest.position))
        .applyQuaternion(basis)
        .multiplyScalar(policy.translationScale);
      const targetPosition = new THREE.Vector3(...targetRest.position).add(displacement);
      target.position = targetPosition.toArray() as [number, number, number];
    }
  }
  return output;
}
