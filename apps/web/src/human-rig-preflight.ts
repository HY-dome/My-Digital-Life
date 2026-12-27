import * as THREE from "three";
import { inspectThreeRigBindPose } from "./three-rig-inspector";
import type { RigSkeleton } from "./rig-retargeter";

export type SkinnedRigPreflight = {
  meshName: string;
  jointCount: number;
  valid: boolean;
  bindPose: RigSkeleton | null;
  error: string | null;
};

/**
 * Inspects each distinct Skeleton used by a SkinnedMesh. A scene can contain
 * multiple skins; each mesh is reported separately so callers must choose the
 * intended target skeleton explicitly. No joint mappings are inferred.
 */
export function inspectSkinnedRigPreflight(modelRoot: THREE.Object3D): SkinnedRigPreflight[] {
  if (!modelRoot || !(modelRoot instanceof THREE.Object3D)) {
    throw new Error("A valid Three.js model root is required");
  }
  modelRoot.updateMatrixWorld(true);
  const results: SkinnedRigPreflight[] = [];
  modelRoot.traverse((object) => {
    const mesh = object as THREE.SkinnedMesh;
    if (!mesh.isSkinnedMesh) return;
    const skeleton = mesh.skeleton;
    try {
      const bindPose = inspectThreeRigBindPose(modelRoot, skeleton);
      results.push({
        meshName: mesh.name || mesh.uuid,
        jointCount: skeleton.bones.length,
        valid: true,
        bindPose,
        error: null
      });
    } catch (error) {
      results.push({
        meshName: mesh.name || mesh.uuid,
        jointCount: skeleton?.bones?.length ?? 0,
        valid: false,
        bindPose: null,
        error: error instanceof Error ? error.message : "Unknown bind-pose inspection error"
      });
    }
  });
  return results;
}
