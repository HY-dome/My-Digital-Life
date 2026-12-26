import * as THREE from "three";
import { describe, expect, it } from "vitest";
import { mhrGlobalSkeletonToLocal, validateMhrGlobalSkeleton, type MhrGlobalSkeleton } from "./mhr-skeleton-transforms";

const identity: [number, number, number, number] = [0, 0, 0, 1];

function skeleton(joints: MhrGlobalSkeleton["joints"]): MhrGlobalSkeleton {
  return {
    space: "global",
    coordinate_units: "meters",
    quaternion_order: "xyzw",
    scale_semantics: "uniform_multiplicative",
    joint_count: joints.length,
    joints
  };
}

describe("MHR global skeleton validation", () => {
  it("validates a global hierarchy without deriving local transforms", () => {
    const value = skeleton([
      { index: 0, name: "root", parent_index: -1, global_position_m: [0, 0, 0], global_rotation_xyzw: identity, global_scale: 1 },
      { index: 1, name: "child", parent_index: 0, global_position_m: [0, 1, 0], global_rotation_xyzw: identity, global_scale: 1 }
    ]);
    expect(validateMhrGlobalSkeleton(value)).toBeUndefined();
    expect(() => validateMhrGlobalSkeleton({ ...value, joint_count: 3 }))
      .toThrow(/inconsistent/);
    const oversized = Array.from({ length: 513 }, (_, index) => ({
      index,
      name: `joint_${index}`,
      parent_index: index === 0 ? -1 : index - 1,
      global_position_m: [0, 0, 0] as [number, number, number],
      global_rotation_xyzw: identity,
      global_scale: 1
    }));
    expect(() => validateMhrGlobalSkeleton(skeleton(oversized)))
      .toThrow(/inconsistent/);
    const valid = skeleton([
      { index: 0, name: "root", parent_index: -1, global_position_m: [0, 0, 0], global_rotation_xyzw: identity, global_scale: 1 }
    ]);
    const sparseQuaternion = [0, 0, 0, 1] as [number, number, number, number];
    delete (sparseQuaternion as unknown as number[])[2];
    expect(() => validateMhrGlobalSkeleton(skeleton([
      { ...valid.joints[0], global_rotation_xyzw: sparseQuaternion }
    ]))).toThrow(/transform values/);
    expect(() => validateMhrGlobalSkeleton(skeleton([
      { ...valid.joints[0], global_position_m: [Number.MAX_VALUE, 0, 0] }
    ]))).toThrow(/transform values/);
    expect(() => validateMhrGlobalSkeleton(skeleton([
      { ...valid.joints[0], global_scale: Number.MAX_VALUE }
    ]))).toThrow(/transform values/);
  });
});

describe("mhrGlobalSkeletonToLocal", () => {
  it("preserves root global transform and derives child local translation", () => {
    const result = mhrGlobalSkeletonToLocal(skeleton([
      { index: 0, name: "root", parent_index: -1, global_position_m: [1, 0, 0], global_rotation_xyzw: identity, global_scale: 1 },
      { index: 1, name: "child", parent_index: 0, global_position_m: [1, 2, 0], global_rotation_xyzw: identity, global_scale: 1 }
    ]));
    expect(result[0].local_position_m).toEqual([1, 0, 0]);
    expect(result[1].local_position_m).toEqual([0, 2, 0]);
    expect(result[1].local_rotation_xyzw).toEqual(identity);
  });

  it("accounts for parent rotation and uniform scale", () => {
    const halfTurn: [number, number, number, number] = [0, 0, Math.SQRT1_2, Math.SQRT1_2];
    const result = mhrGlobalSkeletonToLocal(skeleton([
      { index: 0, name: "root", parent_index: -1, global_position_m: [0, 0, 0], global_rotation_xyzw: halfTurn, global_scale: 2 },
      { index: 1, name: "child", parent_index: 0, global_position_m: [-4, 0, 0], global_rotation_xyzw: halfTurn, global_scale: 1 }
    ]));
    expect(result[1].local_position_m[0]).toBeCloseTo(0);
    expect(result[1].local_position_m[1]).toBeCloseTo(2);
    expect(result[1].local_position_m[2]).toBeCloseTo(0);
    expect(result[1].local_scale).toBeCloseTo(0.5);
  });

  it("supports parent indices that appear after their child", () => {
    const result = mhrGlobalSkeletonToLocal(skeleton([
      { index: 0, name: "child", parent_index: 1, global_position_m: [0, 2, 0], global_rotation_xyzw: identity, global_scale: 1 },
      { index: 1, name: "root", parent_index: -1, global_position_m: [0, 0, 0], global_rotation_xyzw: identity, global_scale: 1 }
    ]));
    expect(result[0].local_position_m).toEqual([0, 2, 0]);
    expect(result[1].parent_index).toBe(-1);
  });

  it("rejects duplicate names, invalid parents, cycles, and multiple roots", () => {
    expect(() => mhrGlobalSkeletonToLocal(skeleton([
      { index: 0, name: "root", parent_index: -1, global_position_m: [0, 0, 0], global_rotation_xyzw: identity, global_scale: 1 },
      { index: 1, name: "root", parent_index: 0, global_position_m: [0, 1, 0], global_rotation_xyzw: identity, global_scale: 1 }
    ]))).toThrow(/duplicate/);
    expect(() => mhrGlobalSkeletonToLocal(skeleton([
      { index: 0, name: "root", parent_index: -1, global_position_m: [0, 0, 0], global_rotation_xyzw: identity, global_scale: 1 },
      { index: 1, name: "child", parent_index: 8, global_position_m: [0, 1, 0], global_rotation_xyzw: identity, global_scale: 1 }
    ]))).toThrow(/parent index/);
    expect(() => mhrGlobalSkeletonToLocal(skeleton([
      { index: 0, name: "root", parent_index: -1, global_position_m: [0, 0, 0], global_rotation_xyzw: identity, global_scale: 1 },
      { index: 1, name: "a", parent_index: 2, global_position_m: [0, 1, 0], global_rotation_xyzw: identity, global_scale: 1 },
      { index: 2, name: "b", parent_index: 1, global_position_m: [0, 2, 0], global_rotation_xyzw: identity, global_scale: 1 }
    ]))).toThrow(/cycle/);
    expect(() => mhrGlobalSkeletonToLocal(skeleton([
      { index: 0, name: "root-a", parent_index: -1, global_position_m: [0, 0, 0], global_rotation_xyzw: identity, global_scale: 1 },
      { index: 1, name: "root-b", parent_index: -1, global_position_m: [0, 1, 0], global_rotation_xyzw: identity, global_scale: 1 }
    ]))).toThrow(/exactly one root/);
  });

  it("rejects malformed metadata, non-finite transforms, and zero quaternions", () => {
    const valid = skeleton([
      { index: 0, name: "root", parent_index: -1, global_position_m: [0, 0, 0], global_rotation_xyzw: identity, global_scale: 1 }
    ]);
    expect(() => mhrGlobalSkeletonToLocal({ ...valid, coordinate_units: "centimeters" } as unknown as MhrGlobalSkeleton))
      .toThrow(/metadata/);
    expect(() => mhrGlobalSkeletonToLocal(skeleton([
      { ...valid.joints[0], global_position_m: [Number.NaN, 0, 0] }
    ]))).toThrow(/transform values/);
    expect(() => mhrGlobalSkeletonToLocal(skeleton([
      { ...valid.joints[0], global_rotation_xyzw: [0, 0, 0, 0] }
    ]))).toThrow(/Zero quaternion/);
  });
  it("round-trips nested global transforms through local parent space", () => {
    const rootRotation = new THREE.Quaternion().setFromEuler(
      new THREE.Euler(0.2, -0.35, 0.1)
    );
    const childRotation = new THREE.Quaternion().setFromEuler(
      new THREE.Euler(-0.1, 0.25, 0.4)
    );
    const leafRotation = new THREE.Quaternion().setFromEuler(
      new THREE.Euler(0.3, 0.05, -0.2)
    );
    const source = skeleton([
      { index: 0, name: "root", parent_index: -1, global_position_m: [0.4, 1.1, -0.2], global_rotation_xyzw: rootRotation.toArray() as [number, number, number, number], global_scale: 1.7 },
      { index: 1, name: "child", parent_index: 0, global_position_m: [0.8, 1.6, 0.3], global_rotation_xyzw: childRotation.toArray() as [number, number, number, number], global_scale: 0.85 },
      { index: 2, name: "leaf", parent_index: 1, global_position_m: [1.0, 1.9, 0.9], global_rotation_xyzw: leafRotation.toArray() as [number, number, number, number], global_scale: 1.2 }
    ]);
    const local = mhrGlobalSkeletonToLocal(source);
    const reconstructed = new Map<number, { position: THREE.Vector3; rotation: THREE.Quaternion; scale: number }>();
    for (const joint of local) {
      if (joint.parent_index === -1) {
        reconstructed.set(joint.index, {
          position: new THREE.Vector3(...joint.local_position_m),
          rotation: new THREE.Quaternion(...joint.local_rotation_xyzw),
          scale: joint.local_scale
        });
        continue;
      }
      const parent = reconstructed.get(joint.parent_index)!;
      const localPosition = new THREE.Vector3(...joint.local_position_m);
      const position = localPosition.multiplyScalar(parent.scale).applyQuaternion(parent.rotation).add(parent.position);
      const rotation = parent.rotation.clone().multiply(new THREE.Quaternion(...joint.local_rotation_xyzw)).normalize();
      reconstructed.set(joint.index, { position, rotation, scale: parent.scale * joint.local_scale });
    }
    source.joints.forEach((joint) => {
      const actual = reconstructed.get(joint.index)!;
      expect(actual.position.toArray()[0]).toBeCloseTo(joint.global_position_m[0], 6);
      expect(actual.position.toArray()[1]).toBeCloseTo(joint.global_position_m[1], 6);
      expect(actual.position.toArray()[2]).toBeCloseTo(joint.global_position_m[2], 6);
      const expected = new THREE.Quaternion(...joint.global_rotation_xyzw).normalize();
      expect(Math.abs(actual.rotation.dot(expected))).toBeCloseTo(1, 6);
      expect(actual.scale).toBeCloseTo(joint.global_scale, 6);
    });
  });
  it("preserves a 127-joint hierarchy when parents appear after children", () => {
    const count = 127;
    const global: Array<MhrGlobalSkeleton["joints"][number] | undefined> = new Array(count);
    const expectedLocal: Array<{ position: THREE.Vector3; rotation: THREE.Quaternion; scale: number } | undefined> = new Array(count);

    const rootRotation = new THREE.Quaternion().setFromEuler(new THREE.Euler(0.12, -0.2, 0.08));
    global[count - 1] = {
      index: count - 1, name: `joint_${count - 1}`, parent_index: -1,
      global_position_m: [0.2, 0.9, -0.1],
      global_rotation_xyzw: rootRotation.toArray() as [number, number, number, number],
      global_scale: 1.1
    };
    expectedLocal[count - 1] = {
      position: new THREE.Vector3(0.2, 0.9, -0.1),
      rotation: rootRotation.clone(), scale: 1.1
    };

    for (let index = count - 2; index >= 0; index -= 1) {
      const parent = global[index + 1]!;
      const parentPosition = new THREE.Vector3(...parent.global_position_m);
      const parentRotation = new THREE.Quaternion(...parent.global_rotation_xyzw);
      const localPosition = new THREE.Vector3(
        0.001 * (index + 1), 0.002 * ((index % 7) - 3), -0.0015 * (index % 5)
      );
      const localRotation = new THREE.Quaternion().setFromEuler(new THREE.Euler(
        0.001 * (index % 11), -0.0015 * (index % 13), 0.002 * (index % 17)
      ));
      const localScale = 0.995 + (index % 5) * 0.002;
      const globalPosition = localPosition.clone()
        .multiplyScalar(parent.global_scale)
        .applyQuaternion(parentRotation)
        .add(parentPosition);
      const globalRotation = parentRotation.clone().multiply(localRotation).normalize();
      global[index] = {
        index, name: `joint_${index}`, parent_index: index + 1,
        global_position_m: globalPosition.toArray() as [number, number, number],
        global_rotation_xyzw: globalRotation.toArray() as [number, number, number, number],
        global_scale: parent.global_scale * localScale
      };
      expectedLocal[index] = { position: localPosition, rotation: localRotation, scale: localScale };
    }

    const converted = mhrGlobalSkeletonToLocal(skeleton(global as MhrGlobalSkeleton["joints"]));
    expect(converted).toHaveLength(127);
    converted.forEach((joint, index) => {
      const expected = expectedLocal[index]!;
      expect(joint.parent_index).toBe(index === count - 1 ? -1 : index + 1);
      joint.local_position_m.forEach((value, axis) =>
        expect(value).toBeCloseTo(expected.position.toArray()[axis], 6)
      );
      const actualRotation = new THREE.Quaternion(...joint.local_rotation_xyzw).normalize();
      expect(Math.abs(actualRotation.dot(expected.rotation))).toBeCloseTo(1, 6);
      expect(joint.local_scale).toBeCloseTo(expected.scale, 6);
    });
  });


});
