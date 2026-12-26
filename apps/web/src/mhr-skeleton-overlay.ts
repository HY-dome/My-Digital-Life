import * as THREE from "three";
import { mhrGlobalSkeletonToLocal, type MhrGlobalSkeleton } from "./mhr-skeleton-transforms";

export class MhrSkeletonOverlay {
  readonly group = new THREE.Group();
  private readonly pointsGeometry = new THREE.BufferGeometry();
  private readonly bonesGeometry = new THREE.BufferGeometry();
  private readonly points: THREE.Points;
  private readonly bones: THREE.LineSegments;
  private disposed = false;

  constructor(skeleton: MhrGlobalSkeleton) {
    this.group.name = "MHR_SKELETON_DIAGNOSTIC_OVERLAY";
    this.points = new THREE.Points(
      this.pointsGeometry,
      new THREE.PointsMaterial({ color: 0xffd36a, size: 0.018, sizeAttenuation: true })
    );
    this.bones = new THREE.LineSegments(
      this.bonesGeometry,
      new THREE.LineBasicMaterial({ color: 0x52e6d0, transparent: true, opacity: 0.88 })
    );
    this.points.name = "MHR_SKELETON_JOINT_POINTS";
    this.bones.name = "MHR_SKELETON_BONE_LINES";
    this.group.add(this.bones, this.points);
    this.update(skeleton);
  }

  update(skeleton: MhrGlobalSkeleton): void {
    if (this.disposed) throw new Error("MHR skeleton overlay is disposed");
    mhrGlobalSkeletonToLocal(skeleton);
    const points = new Float32Array(skeleton.joints.length * 3);
    const bones = new Float32Array((skeleton.joints.length - 1) * 6);
    let boneOffset = 0;

    skeleton.joints.forEach((joint, index) => {
      points.set(joint.global_position_m, index * 3);
      if (joint.parent_index === -1) return;
      const parent = skeleton.joints[joint.parent_index];
      bones.set(parent.global_position_m, boneOffset);
      bones.set(joint.global_position_m, boneOffset + 3);
      boneOffset += 6;
    });

    this.pointsGeometry.setAttribute("position", new THREE.BufferAttribute(points, 3));
    this.bonesGeometry.setAttribute("position", new THREE.BufferAttribute(bones, 3));
    this.pointsGeometry.computeBoundingSphere();
    this.bonesGeometry.computeBoundingSphere();
  }

  dispose(): void {
    if (this.disposed) return;
    this.group.remove(this.bones, this.points);
    this.pointsGeometry.dispose();
    this.bonesGeometry.dispose();
    (this.points.material as THREE.Material).dispose();
    (this.bones.material as THREE.Material).dispose();
    this.disposed = true;
  }
}
