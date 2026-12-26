import * as THREE from "three";

export type MhrGlobalJoint = {
  index: number;
  name: string;
  parent_index: number;
  global_position_m: [number, number, number];
  global_rotation_xyzw: [number, number, number, number];
  global_scale: number;
};

export type MhrGlobalSkeleton = {
  space: "global";
  coordinate_units: "meters";
  quaternion_order: "xyzw";
  scale_semantics: "uniform_multiplicative";
  joint_count: number;
  joints: MhrGlobalJoint[];
};

export type MhrLocalJoint = {
  index: number;
  name: string;
  parent_index: number;
  local_position_m: [number, number, number];
  local_rotation_xyzw: [number, number, number, number];
  local_scale: number;
};

const FLOAT32_MAX = 3.4028234663852886e38;

const finiteTuple = (values: number[], length: number): boolean => {
  if (!Array.isArray(values) || values.length !== length) return false;
  // Array#every skips holes; inspect every numeric slot explicitly and ensure
  // values survive conversion to the Float32 GPU buffers used by the overlay.
  for (let index = 0; index < length; index += 1) {
    const value = values[index];
    if (typeof value !== "number" || !Number.isFinite(value) ||
        Math.abs(value) > FLOAT32_MAX) return false;
  }
  return true;
};

/**
 * Validates MHR's global skeleton contract without allocating transform objects.
 * This is suitable for per-frame diagnostics that only consume global positions.
 */
export function validateMhrGlobalSkeleton(skeleton: MhrGlobalSkeleton): void {
  if (!skeleton || skeleton.space !== "global" ||
      skeleton.coordinate_units !== "meters" ||
      skeleton.quaternion_order !== "xyzw" ||
      skeleton.scale_semantics !== "uniform_multiplicative" ||
      !Array.isArray(skeleton.joints) ||
      !Number.isInteger(skeleton.joint_count) ||
      skeleton.joint_count !== skeleton.joints.length ||
      skeleton.joint_count < 1 || skeleton.joint_count > 512) {
    throw new Error("Unsupported or inconsistent MHR global skeleton metadata");
  }

  const joints = skeleton.joints;
  const names = new Set<string>();
  let rootCount = 0;
  joints.forEach((joint, index) => {
    if (!joint || joint.index !== index || typeof joint.name !== "string" ||
        !joint.name.trim() || names.has(joint.name)) {
      throw new Error(`Invalid or duplicate MHR joint identity at index ${index}`);
    }
    names.add(joint.name);
    if (!Number.isInteger(joint.parent_index) ||
        joint.parent_index < -1 || joint.parent_index >= joints.length ||
        joint.parent_index === index) {
      throw new Error(`Invalid parent index for MHR joint ${joint.name}`);
    }
    if (joint.parent_index === -1) rootCount += 1;
    if (!finiteTuple(joint.global_position_m, 3) ||
        !finiteTuple(joint.global_rotation_xyzw, 4) ||
        !Number.isFinite(joint.global_scale) || joint.global_scale <= 0 ||
        joint.global_scale > FLOAT32_MAX) {
      throw new Error(`Invalid transform values for MHR joint ${joint.name}`);
    }
    if (Math.hypot(...joint.global_rotation_xyzw) < 1e-8) {
      throw new Error(`Zero quaternion for MHR joint ${joint.name}`);
    }
  });

  if (rootCount !== 1) {
    throw new Error(`MHR skeleton must have exactly one root; received ${rootCount}`);
  }

  // Walk parent chains iteratively: malformed deep hierarchies must not
  // exhaust the JavaScript call stack during frame validation.
  const visitState = new Uint8Array(joints.length);
  for (let start = 0; start < joints.length; start += 1) {
    if (visitState[start] === 2) continue;
    const path: number[] = [];
    let current = start;
    while (current !== -1 && visitState[current] !== 2) {
      if (visitState[current] === 1) {
        throw new Error("MHR skeleton hierarchy contains a cycle");
      }
      visitState[current] = 1;
      path.push(current);
      current = joints[current].parent_index;
    }
    path.forEach((index) => { visitState[index] = 2; });
  }
}

/**
 * Converts MHR global joint transforms to transforms relative to each
 * immediate parent. This preserves MHR's coordinate basis and hierarchy;
 * it does not retarget to a different GLB rest pose or axis convention.
 */
export function mhrGlobalSkeletonToLocal(skeleton: MhrGlobalSkeleton): MhrLocalJoint[] {
  validateMhrGlobalSkeleton(skeleton);
  const joints = skeleton.joints;
  const globalPositions: THREE.Vector3[] = [];
  const globalRotations: THREE.Quaternion[] = [];
  const globalScales: number[] = [];
  joints.forEach((joint) => {
    globalPositions.push(new THREE.Vector3(...joint.global_position_m));
    globalRotations.push(new THREE.Quaternion(...joint.global_rotation_xyzw).normalize());
    globalScales.push(joint.global_scale);
  });

  return joints.map((joint, index) => {
    const parentIndex = joint.parent_index;
    if (parentIndex === -1) {
      return {
        index,
        name: joint.name,
        parent_index: -1,
        local_position_m: globalPositions[index].toArray() as [number, number, number],
        local_rotation_xyzw: globalRotations[index].toArray() as [number, number, number, number],
        local_scale: globalScales[index]
      };
    }

    const parentRotationInverse = globalRotations[parentIndex].clone().invert();
    const localPosition = globalPositions[index].clone()
      .sub(globalPositions[parentIndex])
      .applyQuaternion(parentRotationInverse)
      .multiplyScalar(1 / globalScales[parentIndex]);
    const localRotation = parentRotationInverse.multiply(globalRotations[index]).normalize();
    const localScale = globalScales[index] / globalScales[parentIndex];

    return {
      index,
      name: joint.name,
      parent_index: parentIndex,
      local_position_m: localPosition.toArray() as [number, number, number],
      local_rotation_xyzw: localRotation.toArray() as [number, number, number, number],
      local_scale: localScale
    };
  });
}
