import { describe, expect, it } from "vitest";
import * as THREE from "three";
import { inspectThreeRig, inspectThreeRigBindPose } from "./three-rig-inspector";

describe("inspectThreeRig", () => {
  it("extracts root and child local transforms", () => {
    const root = new THREE.Group();
    root.position.set(2, 0, 0);
    const pelvis = new THREE.Bone();
    pelvis.name = "pelvis";
    pelvis.position.set(0, 1, 0);
    const spine = new THREE.Bone();
    spine.name = "spine";
    spine.position.set(0, 0.5, 0);
    root.add(pelvis);
    pelvis.add(spine);

    const result = inspectThreeRig(root);
    expect(result.joints.map((joint) => [joint.name, joint.parentIndex])).toEqual([
      ["pelvis", -1], ["spine", 0]
    ]);
    expect(result.joints[0].position).toEqual([0, 1, 0]);
    expect(result.joints[1].position).toEqual([0, 0.5, 0]);
  });

  it("includes intermediary non-bone transforms in the child local transform", () => {
    const root = new THREE.Group();
    const parent = new THREE.Bone();
    parent.name = "parent";
    const helper = new THREE.Group();
    helper.position.set(0, 0.25, 0);
    const child = new THREE.Bone();
    child.name = "child";
    child.position.set(0, 0.75, 0);
    root.add(parent);
    parent.add(helper);
    helper.add(child);

    const result = inspectThreeRig(root);
    expect(result.joints[1].parentIndex).toBe(0);
    expect(result.joints[1].position[1]).toBeCloseTo(1);
  });

  it("accounts for model-root transforms and rotated parents", () => {
    const root = new THREE.Group();
    root.position.set(5, 0, 0);
    const parent = new THREE.Bone();
    parent.name = "parent";
    parent.rotation.z = Math.PI / 2;
    const child = new THREE.Bone();
    child.name = "child";
    child.position.set(1, 0, 0);
    root.add(parent);
    parent.add(child);

    const result = inspectThreeRig(root);
    expect(result.joints[0].position).toEqual([0, 0, 0]);
    expect(result.joints[1].position[0]).toBeCloseTo(1);
    expect(result.joints[1].position[1]).toBeCloseTo(0);
  });

  it("rejects rigs without bones and duplicate or empty bone names", () => {
    expect(() => inspectThreeRig(new THREE.Group())).toThrow(/no bones/);
    const root = new THREE.Group();
    const first = new THREE.Bone();
    const second = new THREE.Bone();
    first.name = "same";
    second.name = "same";
    root.add(first, second);
    expect(() => inspectThreeRig(root)).toThrow(/unique/);
  });

  it("extracts stored bind pose rather than the currently animated bone pose", () => {
    const root = new THREE.Group();
    const pelvis = new THREE.Bone();
    pelvis.name = "pelvis";
    pelvis.position.set(0, 1, 0);
    const spine = new THREE.Bone();
    spine.name = "spine";
    spine.position.set(0, 0.5, 0);
    root.add(pelvis);
    pelvis.add(spine);
    root.updateMatrixWorld(true);

    const inverses = [pelvis, spine].map((bone) => bone.matrixWorld.clone().invert());
    const skeleton = new THREE.Skeleton([pelvis, spine], inverses);
    pelvis.position.y = 3;
    spine.position.y = 2;

    const result = inspectThreeRigBindPose(root, skeleton);
    expect(result.joints[0].position[1]).toBeCloseTo(1);
    expect(result.joints[1].position[1]).toBeCloseTo(0.5);
    expect(result.joints.map((joint) => joint.parentIndex)).toEqual([-1, 0]);
  });

  it("rejects mismatched bind inverse counts", () => {
    const root = new THREE.Group();
    const bone = new THREE.Bone();
    const child = new THREE.Bone();
    bone.name = "root";
    child.name = "child";
    root.add(bone);
    bone.add(child);
    const skeleton = new THREE.Skeleton([bone, child]);
    skeleton.boneInverses.length = 0;
    expect(() => inspectThreeRigBindPose(root, skeleton)).toThrow(/valid bound/);
  });

});
