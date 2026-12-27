import { describe, expect, it } from "vitest";
import { MhrRigFrameIngestor, type MhrRigFrameEnvelope } from "./mhr-rig-frame-ingestor";
import { TimestampedRigPoseBuffer } from "./timestamped-rig-pose-buffer";
import type { MhrGlobalSkeleton } from "./mhr-skeleton-transforms";

const identity: [number, number, number, number] = [0, 0, 0, 1];
const skeleton = (x: number): MhrGlobalSkeleton => ({
  space: "global", coordinate_units: "meters", quaternion_order: "xyzw",
  scale_semantics: "uniform_multiplicative", joint_count: 2,
  joints: [
    { index: 0, name: "root", parent_index: -1, global_position_m: [x, 0, 0], global_rotation_xyzw: identity, global_scale: 1 },
    { index: 1, name: "child", parent_index: 0, global_position_m: [x, 1, 0], global_rotation_xyzw: identity, global_scale: 1 }
  ]
});
const frame = (sequence: number, timestampMs: number, x = 0): MhrRigFrameEnvelope =>
  ({ sequence, timestampMs, skeleton: skeleton(x) });

describe("MhrRigFrameIngestor", () => {
  it("requires explicit start and converts global frames to buffered local rigs", () => {
    const buffer = new TimestampedRigPoseBuffer();
    const ingestor = new MhrRigFrameIngestor(buffer);
    expect(ingestor.ingest(frame(1, 0))).toMatchObject({ accepted: false, reason: "not-running" });
    ingestor.start();
    expect(ingestor.ingest(frame(1, 0, 2))).toEqual({ accepted: true, sequence: 1, bufferedFrames: 1 });
    expect(buffer.sample(0)?.skeleton.joints[0].position).toEqual([2, 0, 0]);
    expect(buffer.sample(0)?.skeleton.joints[1].position).toEqual([0, 1, 0]);
    expect(ingestor.metrics).toEqual({ accepted: 1, rejected: 1, lastAcceptedSequence: 1, bufferedFrames: 1 });
  });
  it("rejects duplicate and older sequence numbers", () => {
    const ingestor = new MhrRigFrameIngestor(new TimestampedRigPoseBuffer());
    ingestor.start();
    expect(ingestor.ingest(frame(4, 0)).accepted).toBe(true);
    expect(ingestor.ingest(frame(4, 10))).toMatchObject({ accepted: false, reason: "duplicate-or-old-sequence" });
    expect(ingestor.ingest(frame(3, 20))).toMatchObject({ accepted: false, reason: "duplicate-or-old-sequence" });
    expect(ingestor.metrics.accepted).toBe(1);
    expect(ingestor.metrics.rejected).toBe(2);
  });
  it("does not consume sequence numbers for malformed frames", () => {
    const ingestor = new MhrRigFrameIngestor(new TimestampedRigPoseBuffer());
    ingestor.start();
    const malformed = frame(7, 0);
    malformed.skeleton.joints[0].global_rotation_xyzw = [0, 0, 0, 0];
    expect(ingestor.ingest(malformed)).toMatchObject({ accepted: false, reason: "invalid-frame" });
    expect(ingestor.ingest(frame(7, 0)).accepted).toBe(true);
  });
  it("pause blocks ingestion; stop clears data and requires explicit restart", () => {
    const buffer = new TimestampedRigPoseBuffer();
    const ingestor = new MhrRigFrameIngestor(buffer);
    ingestor.start();
    expect(ingestor.ingest(frame(1, 0)).accepted).toBe(true);
    ingestor.pause();
    expect(ingestor.ingest(frame(2, 10))).toMatchObject({ accepted: false, reason: "not-running" });
    ingestor.stop();
    expect(buffer.size).toBe(0);
    expect(ingestor.state).toBe("stopped");
    expect(ingestor.ingest(frame(2, 20))).toMatchObject({ accepted: false, reason: "not-running" });
    ingestor.start();
    expect(ingestor.ingest(frame(1, 30)).accepted).toBe(true);
  });
});
