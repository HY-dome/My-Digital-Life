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


/**
 * Reads the bind/rest transforms stored by a Three.js Skeleton. Unlike
 * inspectThreeRig(), this does not treat the currently posed bone transforms
 * as rest pose. A single skeleton must be supplied explicitly because one
 * scene can contain multiple independently bound skins.
 */
export function inspectThreeRigBindPose(
  modelRoot: THREE.Object3D,
  skeleton: THREE.Skeleton
): RigSkeleton {
  if (!modelRoot || !(modelRoot instanceof THREE.Object3D) ||
      !skeleton || !Array.isArray(skeleton.bones) ||
      !Array.isArray(skeleton.boneInverses) ||
      skeleton.bones.length === 0 ||
      skeleton.bones.length !== skeleton.boneInverses.length) {
    throw new Error("A model root and a valid bound Three.js skeleton are required");
  }

  modelRoot.updateMatrixWorld(true);
  const bones = skeleton.bones;
  const indices = new Map<THREE.Bone, number>();
  const names = new Set<string>();
  bones.forEach((bone, index) => {
    if (!bone.name.trim() || names.has(bone.name)) {
      throw new Error(`Bind-pose bone names must be non-empty and unique: "${bone.name}"`);
    }
    if (bone !== modelRoot && !modelRoot.getObjectById(bone.id)) {
      throw new Error(`Skeleton bone is outside the supplied model root: ${bone.name}`);
    }
    names.add(bone.name);
    indices.set(bone, index);
  });

  const bindWorldMatrices = skeleton.boneInverses.map((inverse, index) => {
    if (!inverse || !inverse.elements.every(Number.isFinite) ||
        Math.abs(inverse.determinant()) < 1e-12) {
      throw new Error(`Invalid inverse bind matrix for ${bones[index].name}`);
    }
    return inverse.clone().invert();
  });

  const inverseRoot = modelRoot.matrixWorld.clone().invert();
  if (!inverseRoot.elements.every(Number.isFinite) ||
      Math.abs(modelRoot.matrixWorld.determinant()) < 1e-12) {
    throw new Error("Model root has a non-invertible world transform");
  }

  const joints = bones.map((bone, index) => {
    let parent: THREE.Object3D | null = bone.parent;
    while (parent && parent !== modelRoot && !(parent as THREE.Bone).isBone) {
      parent = parent.parent;
    }
    const parentIndex = parent && (parent as THREE.Bone).isBone
      ? indices.get(parent as THREE.Bone)
      : -1;
    if (parentIndex === undefined) {
      throw new Error(`Bind-pose parent is outside the supplied skeleton: ${bone.name}`);
    }

    const reference = parentIndex === -1
      ? modelRoot.matrixWorld
      : bindWorldMatrices[parentIndex];
    const relative = reference.clone().invert().multiply(bindWorldMatrices[index]);
    const position = new THREE.Vector3();
    const quaternion = new THREE.Quaternion();
    const scale = new THREE.Vector3();
    relative.decompose(position, quaternion, scale);
    if (![...position.toArray(), ...quaternion.toArray(), ...scale.toArray()].every(Number.isFinite) ||
        scale.x <= 0 || scale.y <= 0 || scale.z <= 0 ||
        quaternion.lengthSq() < 1e-16) {
      throw new Error(`Invalid bind-pose transform for ${bone.name}`);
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
