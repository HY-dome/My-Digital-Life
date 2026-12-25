import { describe, expect, it } from "vitest";
import * as THREE from "three";
import { inspectSkinnedRigPreflight } from "./human-rig-preflight";

describe("inspectSkinnedRigPreflight", () => {
  it("reports a valid bind pose for each skinned mesh", () => {
    const root = new THREE.Group();
    const hip = new THREE.Bone();
    hip.name = "hip";
    const spine = new THREE.Bone();
    spine.name = "spine";
    spine.position.y = 1;
    root.add(hip);
    hip.add(spine);
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.Float32BufferAttribute([0, 0, 0], 3));
    const mesh = new THREE.SkinnedMesh(geometry, new THREE.MeshBasicMaterial());
    mesh.name = "body";
    root.add(mesh);
    root.updateMatrixWorld(true);
    const skeleton = new THREE.Skeleton([hip, spine]);
    skeleton.calculateInverses();
    mesh.bind(skeleton);

    const result = inspectSkinnedRigPreflight(root);
    expect(result).toHaveLength(1);
    expect(result[0]).toMatchObject({ meshName: "body", jointCount: 2, valid: true, error: null });
    expect(result[0].bindPose?.joints.map((joint) => joint.name)).toEqual(["hip", "spine"]);
  });

  it("reports invalid skeleton metadata without hiding other meshes", () => {
    const root = new THREE.Group();
    const bone = new THREE.Bone();
    bone.name = "root";
    root.add(bone);
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.Float32BufferAttribute([0, 0, 0], 3));
    const mesh = new THREE.SkinnedMesh(geometry, new THREE.MeshBasicMaterial());
    mesh.name = "broken";
    root.add(mesh);
    const brokenSkeleton = new THREE.Skeleton([bone]);
    brokenSkeleton.calculateInverses();
    mesh.bind(brokenSkeleton);

    // SkinnedMesh.bind() may recalculate inverse bind matrices. Corrupt the
    // matrix only after binding so this fixture actually reaches the preflight.
    brokenSkeleton.boneInverses[0].elements[0] = Number.NaN;

    const result = inspectSkinnedRigPreflight(root);
    expect(result).toHaveLength(1);
    expect(result[0].valid).toBe(false);
    expect(result[0].bindPose).toBeNull();
    expect(result[0].error).toMatch(/inverse bind matrix|valid bound/i);
  });

  it("returns an empty list for models without skinned meshes", () => {
    expect(inspectSkinnedRigPreflight(new THREE.Group())).toEqual([]);
  });
});
