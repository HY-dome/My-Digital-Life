import { mhrGlobalSkeletonToLocal, type MhrGlobalSkeleton } from "./mhr-skeleton-transforms";
import { TimestampedRigPoseBuffer } from "./timestamped-rig-pose-buffer";
import type { RigSkeleton } from "./rig-retargeter";

export type MhrRigFrameEnvelope = {
  sequence: number;
  timestampMs: number;
  skeleton: MhrGlobalSkeleton;
};
export type MhrRigIngestState = "stopped" | "running" | "paused";
export type MhrRigIngestResult =
  | { accepted: true; sequence: number; bufferedFrames: number }
  | { accepted: false; reason: "not-running" | "invalid-sequence" | "duplicate-or-old-sequence" | "invalid-frame"; detail?: string };
export type MhrRigIngestMetrics = {
  accepted: number;
  rejected: number;
  lastAcceptedSequence: number | null;
  bufferedFrames: number;
};

/** Transport-neutral MHR frame validation and global-to-local ingestion gate. */
export class MhrRigFrameIngestor {
  private ingestState: MhrRigIngestState = "stopped";
  private acceptedCount = 0;
  private rejectedCount = 0;
  private lastSequence: number | null = null;

  constructor(readonly buffer: TimestampedRigPoseBuffer) {
    if (!buffer || typeof buffer.push !== "function" || typeof buffer.clear !== "function") {
      throw new Error("A timestamped rig pose buffer is required");
    }
  }
  get state(): MhrRigIngestState { return this.ingestState; }
  get metrics(): MhrRigIngestMetrics {
    return { accepted: this.acceptedCount, rejected: this.rejectedCount,
      lastAcceptedSequence: this.lastSequence, bufferedFrames: this.buffer.size };
  }
  start(): void { this.ingestState = "running"; }
  pause(): void { if (this.ingestState === "running") this.ingestState = "paused"; }
  stop(): void {
    this.ingestState = "stopped";
    this.lastSequence = null;
    this.buffer.clear();
  }
  ingest(frame: MhrRigFrameEnvelope): MhrRigIngestResult {
    if (this.ingestState !== "running") {
      this.rejectedCount++;
      return { accepted: false, reason: "not-running" };
    }
    if (!frame || !Number.isSafeInteger(frame.sequence) || frame.sequence < 0) {
      this.rejectedCount++;
      return { accepted: false, reason: "invalid-sequence" };
    }
    if (this.lastSequence !== null && frame.sequence <= this.lastSequence) {
      this.rejectedCount++;
      return { accepted: false, reason: "duplicate-or-old-sequence" };
    }
    try {
      if (!Number.isFinite(frame.timestampMs)) throw new Error("Frame timestamp must be finite");
      const local = mhrGlobalSkeletonToLocal(frame.skeleton);
      const skeleton: RigSkeleton = { joints: local.map((joint) => ({
        name: joint.name, parentIndex: joint.parent_index,
        position: joint.local_position_m, quaternion: joint.local_rotation_xyzw,
        scale: [joint.local_scale, joint.local_scale, joint.local_scale]
      })) };
      this.buffer.push({ timestampMs: frame.timestampMs, skeleton });
      this.lastSequence = frame.sequence;
      this.acceptedCount++;
      return { accepted: true, sequence: frame.sequence, bufferedFrames: this.buffer.size };
    } catch (error) {
      this.rejectedCount++;
      return { accepted: false, reason: "invalid-frame",
        detail: error instanceof Error ? error.message : "Unknown frame validation error" };
    }
  }
}
