import type { RigPoseSample, TimestampedRigPoseBuffer, TimestampedRigFrame } from "./timestamped-rig-pose-buffer";

export type RigPlaybackState = "stopped" | "playing" | "paused";

/**
 * Deterministic playback gate for a timestamped rig buffer.
 * The caller supplies the same clock domain used by incoming frame timestamps.
 * STOP clears buffered frames; PAUSE holds the last sampled pose without
 * advancing the presentation clock. This controller does not own transport
 * or schedule a render loop.
 */
export class RigPosePlaybackController {
  private playbackState: RigPlaybackState = "stopped";
  private presentationDelayMs: number;
  private lastSample: RigPoseSample | null = null;

  constructor(
    readonly buffer: TimestampedRigPoseBuffer,
    presentationDelayMs = 50
  ) {
    if (!buffer || typeof buffer.push !== "function" || typeof buffer.sample !== "function") {
      throw new Error("A timestamped rig pose buffer is required");
    }
    this.validateDelay(presentationDelayMs);
    this.presentationDelayMs = presentationDelayMs;
  }

  get state(): RigPlaybackState {
    return this.playbackState;
  }

  get delayMs(): number {
    return this.presentationDelayMs;
  }

  setPresentationDelay(delayMs: number): void {
    this.validateDelay(delayMs);
    this.presentationDelayMs = delayMs;
  }

  push(frame: TimestampedRigFrame): void {
    this.buffer.push(frame);
  }

  play(): boolean {
    if (this.playbackState === "playing") return true;
    if (this.buffer.size === 0) return false;
    this.playbackState = "playing";
    this.lastSample = null;
    return true;
  }

  pause(): void {
    if (this.playbackState === "playing") this.playbackState = "paused";
  }

  stop(): void {
    this.playbackState = "stopped";
    this.lastSample = null;
    this.buffer.clear();
  }

  reset(): void {
    this.stop();
  }

  sample(nowTimestampMs: number): RigPoseSample | null {
    if (!Number.isFinite(nowTimestampMs)) {
      throw new Error("Playback clock timestamp must be finite");
    }
    if (this.playbackState === "stopped") return null;
    if (this.playbackState === "paused") {
      return this.lastSample ? this.cloneSample(this.lastSample) : null;
    }
    const sampled = this.buffer.sample(nowTimestampMs - this.presentationDelayMs);
    if (!sampled) return null;
    this.lastSample = this.cloneSample(sampled);
    return this.cloneSample(sampled);
  }

  private validateDelay(delayMs: number): void {
    if (!Number.isFinite(delayMs) || delayMs < 0 || delayMs > 2000) {
      throw new Error("Presentation delay must be between 0 and 2000 milliseconds");
    }
  }

  private cloneSample(sample: RigPoseSample): RigPoseSample {
    return {
      timestampMs: sample.timestampMs,
      fromTimestampMs: sample.fromTimestampMs,
      toTimestampMs: sample.toTimestampMs,
      alpha: sample.alpha,
      skeleton: {
        joints: sample.skeleton.joints.map((joint) => ({
          name: joint.name,
          parentIndex: joint.parentIndex,
          position: [...joint.position] as [number, number, number],
          quaternion: [...joint.quaternion] as [number, number, number, number],
          scale: [...joint.scale] as [number, number, number]
        }))
      }
    };
  }
}
