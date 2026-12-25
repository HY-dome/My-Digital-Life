import { describe, expect, it } from "vitest";
import { TimestampedRigPoseBuffer } from "./timestamped-rig-pose-buffer";
import { RigPosePlaybackController } from "./rig-pose-playback-controller";
import type { RigSkeleton } from "./rig-retargeter";

const frame = (timestampMs: number, x: number) => ({
  timestampMs,
  skeleton: {
    joints: [{
      name: "root",
      parentIndex: -1,
      position: [x, 0, 0] as [number, number, number],
      quaternion: [0, 0, 0, 1] as [number, number, number, number],
      scale: [1, 1, 1] as [number, number, number]
    }]
  } satisfies RigSkeleton
});

describe("RigPosePlaybackController", () => {
  it("requires buffered data before play and samples using presentation delay", () => {
    const controller = new RigPosePlaybackController(new TimestampedRigPoseBuffer(), 20);
    expect(controller.state).toBe("stopped");
    expect(controller.play()).toBe(false);
    controller.push(frame(0, 0));
    controller.push(frame(100, 1));
    expect(controller.play()).toBe(true);
    expect(controller.sample(70)?.skeleton.joints[0].position[0]).toBeCloseTo(0.5);
    expect(controller.sample(10)).toBeNull();
  });

  it("pause holds the last valid sample and does not advance the pose", () => {
    const controller = new RigPosePlaybackController(new TimestampedRigPoseBuffer(), 0);
    controller.push(frame(0, 0));
    controller.push(frame(100, 1));
    controller.play();
    const beforePause = controller.sample(40);
    expect(beforePause?.skeleton.joints[0].position[0]).toBeCloseTo(0.4);
    controller.pause();
    expect(controller.state).toBe("paused");
    expect(controller.sample(90)?.timestampMs).toBe(40);
    expect(controller.sample(900)?.skeleton.joints[0].position[0]).toBeCloseTo(0.4);
  });

  it("stop clears the buffer and prevents stale pose reuse", () => {
    const buffer = new TimestampedRigPoseBuffer();
    const controller = new RigPosePlaybackController(buffer, 0);
    controller.push(frame(0, 0));
    controller.push(frame(100, 1));
    controller.play();
    expect(controller.sample(50)).not.toBeNull();
    controller.stop();
    expect(controller.state).toBe("stopped");
    expect(buffer.size).toBe(0);
    expect(controller.sample(60)).toBeNull();
    expect(controller.play()).toBe(false);
  });

  it("returns independent sample data and validates delay and clock", () => {
    const controller = new RigPosePlaybackController(new TimestampedRigPoseBuffer(), 0);
    expect(() => controller.setPresentationDelay(-1)).toThrow(/between 0 and 2000/);
    expect(() => controller.setPresentationDelay(2001)).toThrow(/between 0 and 2000/);
    controller.push(frame(0, 0));
    controller.play();
    const sample = controller.sample(0);
    if (sample) sample.skeleton.joints[0].position[0] = 99;
    expect(controller.sample(1)?.skeleton.joints[0].position[0]).toBe(0);
    expect(() => controller.sample(Number.NaN)).toThrow(/clock timestamp/);
  });
});
