import * as THREE from "three";
import type { RigSkeleton } from "./rig-retargeter";

export type TimestampedRigFrame = {
  timestampMs: number;
  skeleton: RigSkeleton;
};

export type RigPoseBufferOptions = {
  capacity?: number;
  maxInterpolationGapMs?: number;
};

export type RigPoseSample = {
  timestampMs: number;
  skeleton: RigSkeleton;
  fromTimestampMs: number;
  toTimestampMs: number;
  alpha: number;
};

/**
 * Small, ordered buffer for timestamped local-rig frames.
 *
 * Frames must share the exact joint names and parent indices in the same order.
 * Sampling interpolates translations/scales linearly and rotations with slerp.
 * It never extrapolates and refuses to bridge gaps larger than the configured
 * threshold. The caller owns transport, clock synchronization and retargeting.
 */
export class TimestampedRigPoseBuffer {
  private readonly frames: TimestampedRigFrame[] = [];
  private readonly capacity: number;
  private readonly maxInterpolationGapMs: number;

  constructor(options: RigPoseBufferOptions = {}) {
    this.capacity = options.capacity ?? 12;
    this.maxInterpolationGapMs = options.maxInterpolationGapMs ?? 250;
    if (!Number.isInteger(this.capacity) || this.capacity < 2) {
      throw new Error("Pose buffer capacity must be an integer of at least 2");
    }
    if (!Number.isFinite(this.maxInterpolationGapMs) || this.maxInterpolationGapMs <= 0) {
      throw new Error("Maximum interpolation gap must be finite and positive");
    }
  }

  get size(): number {
    return this.frames.length;
  }

  clear(): void {
    this.frames.length = 0;
  }

  push(frame: TimestampedRigFrame): void {
    if (!frame || !Number.isFinite(frame.timestampMs)) {
      throw new Error("Rig frame timestamp must be finite");
    }
    this.validateSkeleton(frame.skeleton);
    const last = this.frames[this.frames.length - 1];
    if (last && frame.timestampMs < last.timestampMs) {
      throw new Error("Out-of-order rig frames are rejected");
    }
    if (last && frame.timestampMs === last.timestampMs) {
      this.assertSameTopology(last.skeleton, frame.skeleton);
      this.frames[this.frames.length - 1] = this.cloneFrame(frame);
      return;
    }
    if (last) this.assertSameTopology(last.skeleton, frame.skeleton);
    this.frames.push(this.cloneFrame(frame));
    if (this.frames.length > this.capacity) this.frames.shift();
  }

  sample(timestampMs: number): RigPoseSample | null {
    if (!Number.isFinite(timestampMs)) {
      throw new Error("Sample timestamp must be finite");
    }
    if (this.frames.length === 0) return null;
    const exactIndex = this.frames.findIndex((frame) => frame.timestampMs === timestampMs);
    if (exactIndex >= 0) {
      const exact = this.frames[exactIndex];
      return {
        timestampMs,
        skeleton: this.cloneFrame(exact).skeleton,
        fromTimestampMs: timestampMs,
        toTimestampMs: timestampMs,
        alpha: 0
      };
    }
    if (this.frames.length < 2) return null;

    let upperIndex = this.frames.findIndex((frame) => frame.timestampMs > timestampMs);
    if (upperIndex < 0) return null;
    if (upperIndex === 0) {
      if (this.frames[0].timestampMs !== timestampMs) return null;
      upperIndex = 1;
    }
    const from = this.frames[upperIndex - 1];
    const to = this.frames[upperIndex];
    const gap = to.timestampMs - from.timestampMs;
    if (gap <= 0 || gap > this.maxInterpolationGapMs ||
        timestampMs < from.timestampMs || timestampMs > to.timestampMs) return null;

    const alpha = (timestampMs - from.timestampMs) / gap;
    const joints = from.skeleton.joints.map((joint, index) => {
      const next = to.skeleton.joints[index];
      const position = joint.position.map((value, axis) =>
        THREE.MathUtils.lerp(value, next.position[axis], alpha)
      ) as [number, number, number];
      const scale = joint.scale.map((value, axis) =>
        THREE.MathUtils.lerp(value, next.scale[axis], alpha)
      ) as [number, number, number];
      const rotation = new THREE.Quaternion(...joint.quaternion).normalize()
        .slerp(new THREE.Quaternion(...next.quaternion).normalize(), alpha);
      return {
        name: joint.name,
        parentIndex: joint.parentIndex,
        position,
        quaternion: rotation.toArray() as [number, number, number, number],
        scale
      };
    });
    return {
      timestampMs,
      skeleton: { joints },
      fromTimestampMs: from.timestampMs,
      toTimestampMs: to.timestampMs,
      alpha
    };
  }

  private cloneFrame(frame: TimestampedRigFrame): TimestampedRigFrame {
    return {
      timestampMs: frame.timestampMs,
      skeleton: {
        joints: frame.skeleton.joints.map((joint) => ({
          name: joint.name,
          parentIndex: joint.parentIndex,
          position: [...joint.position] as [number, number, number],
          quaternion: [...joint.quaternion] as [number, number, number, number],
          scale: [...joint.scale] as [number, number, number]
        }))
      }
    };
  }

  private assertSameTopology(a: RigSkeleton, b: RigSkeleton): void {
    if (a.joints.length !== b.joints.length ||
        a.joints.some((joint, index) =>
          joint.name !== b.joints[index].name || joint.parentIndex !== b.joints[index].parentIndex
        )) {
      throw new Error("Rig frame topology changed within the pose buffer");
    }
  }

  private validateSkeleton(skeleton: RigSkeleton): void {
    if (!skeleton || !Array.isArray(skeleton.joints) || skeleton.joints.length === 0) {
      throw new Error("Rig frame must contain joints");
    }
    const names = new Set<string>();
    let roots = 0;
    skeleton.joints.forEach((joint, index) => {
      if (!joint || typeof joint.name !== "string" || !joint.name.trim() || names.has(joint.name)) {
        throw new Error("Rig frame contains an invalid or duplicate joint name");
      }
      names.add(joint.name);
      if (!Number.isInteger(joint.parentIndex) || joint.parentIndex < -1 ||
          joint.parentIndex >= skeleton.joints.length || joint.parentIndex === index) {
        throw new Error(`Rig frame has an invalid parent for ${joint.name}`);
      }
      if (joint.parentIndex === -1) roots++;
      if (!joint.position || joint.position.length !== 3 || !joint.position.every(Number.isFinite) ||
          !joint.quaternion || joint.quaternion.length !== 4 || !joint.quaternion.every(Number.isFinite) ||
          Math.hypot(...joint.quaternion) < 1e-8 ||
          !joint.scale || joint.scale.length !== 3 || !joint.scale.every(Number.isFinite) ||
          joint.scale.some((value) => value <= 0)) {
        throw new Error(`Rig frame has an invalid transform for ${joint.name}`);
      }
    });
    if (roots !== 1) throw new Error("Rig frame must have exactly one root");
    const visiting = new Set<number>();
    const visited = new Set<number>();
    const visit = (index: number): void => {
      if (visiting.has(index)) throw new Error("Rig frame hierarchy contains a cycle");
      if (visited.has(index)) return;
      visiting.add(index);
      const parent = skeleton.joints[index].parentIndex;
      if (parent !== -1) visit(parent);
      visiting.delete(index);
      visited.add(index);
    };
    skeleton.joints.forEach((_, index) => visit(index));
  }
}
