import { describe, expect, it } from "vitest";
import { mhrGlobalSkeletonToLocal, type MhrGlobalSkeleton } from "./mhr-skeleton-transforms";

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
    const rootRotation = new (await import("three")).Quaternion().setFromEuler(
      new (await import("three")).Euler(0.2, -0.35, 0.1)
    );
    const childRotation = new (await import("three")).Quaternion().setFromEuler(
      new (await import("three")).Euler(-0.1, 0.25, 0.4)
    );
    const leafRotation = new (await import("three")).Quaternion().setFromEuler(
      new (await import("three")).Euler(0.3, 0.05, -0.2)
    );
    const source = skeleton([
      { index: 0, name: "root", parent_index: -1, global_position_m: [0.4, 1.1, -0.2], global_rotation_xyzw: rootRotation.toArray() as [number, number, number, number], global_scale: 1.7 },
      { index: 1, name: "child", parent_index: 0, global_position_m: [0.8, 1.6, 0.3], global_rotation_xyzw: childRotation.toArray() as [number, number, number, number], global_scale: 0.85 },
      { index: 2, name: "leaf", parent_index: 1, global_position_m: [1.0, 1.9, 0.9], global_rotation_xyzw: leafRotation.toArray() as [number, number, number, number], global_scale: 1.2 }
    ]);
    const local = mhrGlobalSkeletonToLocal(source);
    const reconstructed = new Map<number, { position: import("three").Vector3; rotation: import("three").Quaternion; scale: number }>();
    for (const joint of local) {
      if (joint.parent_index === -1) {
        reconstructed.set(joint.index, {
          position: new (await import("three")).Vector3(...joint.local_position_m),
          rotation: new (await import("three")).Quaternion(...joint.local_rotation_xyzw),
          scale: joint.local_scale
        });
        continue;
      }
      const parent = reconstructed.get(joint.parent_index)!;
      const localPosition = new (await import("three")).Vector3(...joint.local_position_m);
      const position = localPosition.multiplyScalar(parent.scale).applyQuaternion(parent.rotation).add(parent.position);
      const rotation = parent.rotation.clone().multiply(new (await import("three")).Quaternion(...joint.local_rotation_xyzw)).normalize();
      reconstructed.set(joint.index, { position, rotation, scale: parent.scale * joint.local_scale });
    }
    source.joints.forEach((joint) => {
      const actual = reconstructed.get(joint.index)!;
      expect(actual.position.toArray()[0]).toBeCloseTo(joint.global_position_m[0], 6);
      expect(actual.position.toArray()[1]).toBeCloseTo(joint.global_position_m[1], 6);
      expect(actual.position.toArray()[2]).toBeCloseTo(joint.global_position_m[2], 6);
      const expected = new (await import("three")).Quaternion(...joint.global_rotation_xyzw).normalize();
      expect(Math.abs(actual.rotation.dot(expected))).toBeCloseTo(1, 6);
      expect(actual.scale).toBeCloseTo(joint.global_scale, 6);
    });
  });

});
