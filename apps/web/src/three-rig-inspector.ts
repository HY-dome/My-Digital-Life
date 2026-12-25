import * as THREE from "three";
import type { RigSkeleton } from "./rig-retargeter";

/**
 * Extracts the currently loaded Three.js bone hierarchy into explicit local
 * transforms. Call before playing clips or applying procedural poses.
 *
 * The root bone is expressed relative to the supplied model root. Descendants
 * are expressed relative to their nearest ancestor bone, including any
 * intervening non-bone Object3D transforms.
 */
export function inspectThreeRig(modelRoot: THREE.Object3D): RigSkeleton {
  if (!modelRoot || !(modelRoot instanceof THREE.Object3D)) {
    throw new Error("A valid Three.js model root is required");
  }

  modelRoot.updateMatrixWorld(true);
  const bones: THREE.Bone[] = [];
  modelRoot.traverse((object) => {
    if ((object as THREE.Bone).isBone) bones.push(object as THREE.Bone);
  });
  if (bones.length === 0) throw new Error("Model contains no bones");

  const names = new Set<string>();
  const indices = new Map<THREE.Bone, number>();
  bones.forEach((bone, index) => {
    if (!bone.name.trim() || names.has(bone.name)) {
      throw new Error(`Bone names must be non-empty and unique: "${bone.name}"`);
    }
    names.add(bone.name);
    indices.set(bone, index);
  });

  const inverseModelRoot = modelRoot.matrixWorld.clone().invert();
  const joints = bones.map((bone) => {
    let parentBone: THREE.Bone | null = bone.parent as THREE.Bone | null;
    while (parentBone && !(parentBone as THREE.Bone).isBone && parentBone !== modelRoot) {
      parentBone = parentBone.parent as THREE.Bone | null;
    }

    const parentIndex = parentBone && (parentBone as THREE.Bone).isBone
      ? indices.get(parentBone as THREE.Bone)
      : -1;
    if (parentIndex === undefined) {
      throw new Error(`Bone parent is outside the inspected rig: ${bone.name}`);
    }

    const referenceWorld = parentIndex === -1
      ? modelRoot.matrixWorld
      : (parentBone as THREE.Bone).matrixWorld;
    const relative = referenceWorld.clone().invert().multiply(bone.matrixWorld);
    const position = new THREE.Vector3();
    const quaternion = new THREE.Quaternion();
    const scale = new THREE.Vector3();
    relative.decompose(position, quaternion, scale);

    if (![...position.toArray(), ...quaternion.toArray(), ...scale.toArray()].every(Number.isFinite) ||
        scale.x <= 0 || scale.y <= 0 || scale.z <= 0 ||
        quaternion.lengthSq() < 1e-16) {
      throw new Error(`Bone has an invalid world transform: ${bone.name}`);
    }

    return {
      name: bone.name,
      parentIndex,
      position: position.toArray() as [number, number, number],
      quaternion: quaternion.normalize().toArray() as [number, number, number, number],
      scale: scale.toArray() as [number, number, number]
    };
  });

  return { joints };
}
