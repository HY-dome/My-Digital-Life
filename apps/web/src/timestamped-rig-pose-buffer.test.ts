import { describe, expect, it } from "vitest";
import { TimestampedRigPoseBuffer, type TimestampedRigFrame } from "./timestamped-rig-pose-buffer";

const frame = (timestampMs: number, y: number, angle = 0): TimestampedRigFrame => ({
  timestampMs,
  skeleton: {
    joints: [
      { name: "root", parentIndex: -1, position: [0, y, 0], quaternion: [0, 0, 0, 1], scale: [1, 1, 1] },
      { name: "arm", parentIndex: 0, position: [0, 1, 0],
        quaternion: [0, 0, Math.sin(angle / 2), Math.cos(angle / 2)], scale: [1, 1, 1] }
    ]
  }
});

describe("TimestampedRigPoseBuffer", () => {
  it("interpolates positions and rotations at a requested timestamp", () => {
    const buffer = new TimestampedRigPoseBuffer();
    buffer.push(frame(100, 0, 0));
    buffer.push(frame(200, 2, Math.PI));
    const sample = buffer.sample(150);
    expect(sample?.alpha).toBeCloseTo(0.5);
    expect(sample?.skeleton.joints[0].position[1]).toBeCloseTo(1);
    expect(Math.abs(sample!.skeleton.joints[1].quaternion[2])).toBeCloseTo(Math.SQRT1_2);
  });

  it("replaces duplicate timestamps, rejects older frames and bounds capacity", () => {
    const buffer = new TimestampedRigPoseBuffer({ capacity: 2 });
    buffer.push(frame(100, 0));
    buffer.push(frame(100, 1));
    expect(buffer.size).toBe(1);
    expect(buffer.sample(100)?.skeleton.joints[0].position[1]).toBe(1);
    buffer.push(frame(200, 2));
    buffer.push(frame(300, 3));
    expect(buffer.size).toBe(2);
    expect(buffer.sample(150)).toBeNull();
    expect(() => buffer.push(frame(250, 4))).toThrow(/Out-of-order/);
  });

  it("does not extrapolate or interpolate across large gaps", () => {
    const buffer = new TimestampedRigPoseBuffer({ maxInterpolationGapMs: 100 });
    buffer.push(frame(100, 0));
    buffer.push(frame(300, 2));
    expect(buffer.sample(200)).toBeNull();
    expect(buffer.sample(301)).toBeNull();
    expect(buffer.sample(99)).toBeNull();
  });

  it("rejects topology changes and invalid frame transforms", () => {
    const buffer = new TimestampedRigPoseBuffer();
    buffer.push(frame(100, 0));
    const changed = frame(200, 1);
    changed.skeleton.joints[1].name = "differentArm";
    expect(() => buffer.push(changed)).toThrow(/topology changed/);
    const invalid = frame(200, 1);
    invalid.skeleton.joints[1].scale[0] = 0;
    expect(() => buffer.push(invalid)).toThrow(/invalid transform/);
  });

  it("clones accepted frames so callers cannot mutate buffered samples", () => {
    const buffer = new TimestampedRigPoseBuffer();
    const first = frame(100, 0);
    buffer.push(first);
    first.skeleton.joints[0].position[1] = 99;
    buffer.push(frame(200, 2));
    expect(buffer.sample(150)?.skeleton.joints[0].position[1]).toBe(1);
  });
});
