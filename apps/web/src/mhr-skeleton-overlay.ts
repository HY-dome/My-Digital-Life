import * as THREE from "three";
import { validateMhrGlobalSkeleton, type MhrGlobalSkeleton } from "./mhr-skeleton-transforms";

export class MhrSkeletonOverlay {
  readonly group = new THREE.Group();
  private readonly pointsGeometry = new THREE.BufferGeometry();
  private readonly bonesGeometry = new THREE.BufferGeometry();
  private readonly points: THREE.Points;
  private readonly bones: THREE.LineSegments;
  private readonly pointPositions: Float32Array;
  private readonly bonePositions: Float32Array;
  private readonly jointNames: string[];
  private readonly parentIndices: number[];
  private disposed = false;

  constructor(skeleton: MhrGlobalSkeleton) {
    validateMhrGlobalSkeleton(skeleton);
    this.jointNames = skeleton.joints.map((joint) => joint.name);
    this.parentIndices = skeleton.joints.map((joint) => joint.parent_index);
    this.pointPositions = new Float32Array(skeleton.joints.length * 3);
    this.bonePositions = new Float32Array((skeleton.joints.length - 1) * 6);
    this.pointsGeometry.setAttribute("position", new THREE.BufferAttribute(this.pointPositions, 3));
    this.bonesGeometry.setAttribute("position", new THREE.BufferAttribute(this.bonePositions, 3));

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
    validateMhrGlobalSkeleton(skeleton);
    if (skeleton.joints.length !== this.jointNames.length ||
        skeleton.joints.some((joint, index) =>
          joint.name !== this.jointNames[index] || joint.parent_index !== this.parentIndices[index]
        )) {
      throw new Error("MHR skeleton overlay topology changed; recreate the overlay");
    }

    let boneOffset = 0;
    skeleton.joints.forEach((joint, index) => {
      this.pointPositions.set(joint.global_position_m, index * 3);
      if (joint.parent_index === -1) return;
      const parent = skeleton.joints[joint.parent_index];
      this.bonePositions.set(parent.global_position_m, boneOffset);
      this.bonePositions.set(joint.global_position_m, boneOffset + 3);
      boneOffset += 6;
    });

    (this.pointsGeometry.getAttribute("position") as THREE.BufferAttribute).needsUpdate = true;
    (this.bonesGeometry.getAttribute("position") as THREE.BufferAttribute).needsUpdate = true;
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
