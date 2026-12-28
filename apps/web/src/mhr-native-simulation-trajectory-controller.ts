import type { RigSkeleton } from "./rig-retargeter";
import {
  createMhrNativeSimulationPoseRequestFromRigFrame
} from "./mhr-native-simulation-rig";
import type { MhrSimulationPoseRequest } from "./mhr-simulation-retarget-request";
import type { TimestampedRigFrame } from "./timestamped-rig-pose-buffer";

export type MhrTrajectoryPlaybackState =
  | "idle" | "playing" | "paused" | "stopped" | "completed" | "error";

export type MhrTrajectoryPlaybackResult = {
  requestId: string;
  status: "applied" | "failed";
  solveResidualRms?: number;
  roundTripPositionRmsM?: number;
  rotationMaxDegrees?: number;
  detail?: string;
};

export type MhrTrajectoryPlaybackMetrics = {
  appliedFrames: number;
  failedFrames: number;
  lastSolveResidualRms: number | null;
  lastRoundTripPositionRmsM: number | null;
  lastRotationMaxDegrees: number | null;
};

export type MhrTrajectoryPlaybackOptions = {
  requestIdPrefix?: string;
  requestTimeoutMs?: number;
  onRequest: (request: MhrSimulationPoseRequest, frameIndex: number) => void;
  onCancelRequest?: (requestId: string) => void;
  onError?: (error: Error) => void;
};

function validateNativeRig(rig: RigSkeleton, label: string): void {
  if (!rig || !Array.isArray(rig.joints) || rig.joints.length !== 127) {
    throw new Error(`MHR ${label} rig must contain 127 joints`);
  }
  const names = new Set<string>();
  let roots = 0;
  for (let index = 0; index < 127; index++) {
    const joint = rig.joints[index];
    if (!joint || typeof joint.name !== "string" || !joint.name.trim() || names.has(joint.name)) {
      throw new Error(`MHR ${label} rig has an empty or duplicate joint name at index ${index}`);
    }
    names.add(joint.name);
    if (!Number.isInteger(joint.parentIndex) || joint.parentIndex < -1 ||
        joint.parentIndex >= 127 || joint.parentIndex === index) {
      throw new Error(`MHR ${label} rig has an invalid parent index at joint ${joint.name}`);
    }
    if (joint.parentIndex === -1) roots++;
    if (!Array.isArray(joint.position) || joint.position.length !== 3 ||
        joint.position.some(value => !Number.isFinite(value))) {
      throw new Error(`MHR ${label} rig has an invalid position at joint ${joint.name}`);
    }
    if (!Array.isArray(joint.quaternion) || joint.quaternion.length !== 4 ||
        joint.quaternion.some(value => !Number.isFinite(value))) {
      throw new Error(`MHR ${label} rig has an invalid quaternion at joint ${joint.name}`);
    }
    const norm = Math.hypot(...joint.quaternion);
    if (norm < 1e-8 || Math.abs(norm - 1) > 1e-3) {
      throw new Error(`MHR ${label} rig quaternion must be normalized at joint ${joint.name}`);
    }
    if (!Array.isArray(joint.scale) || joint.scale.length !== 3 ||
        joint.scale.some(value => !Number.isFinite(value) || value <= 0)) {
      throw new Error(`MHR ${label} rig has an invalid positive scale at joint ${joint.name}`);
    }
  }
  if (roots !== 1) throw new Error(`MHR ${label} rig must contain exactly one root`);
  const states = new Uint8Array(127);
  const visit = (index: number): void => {
    if (states[index] === 1) throw new Error(`MHR ${label} rig hierarchy contains a cycle`);
    if (states[index] === 2) return;
    states[index] = 1;
    const parent = rig.joints[index].parentIndex;
    if (parent >= 0) visit(parent);
    states[index] = 2;
  };
  for (let index = 0; index < 127; index++) visit(index);
}

/**
 * Deterministic single-flight scheduler for timestamped frames in the native
 * 127-joint MHR rig. The host drives pump() with a monotonic clock and calls
 * acknowledge() only after the viewport reports the matching request result.
 * This is a transport/playback controller, not a dynamics solver.
 */
export class MhrNativeSimulationTrajectoryController {
  private readonly frames: TimestampedRigFrame[];
  private readonly targetRest: RigSkeleton;
  private readonly options: MhrTrajectoryPlaybackOptions;
  private readonly requestIdPrefix: string;
  private stateValue: MhrTrajectoryPlaybackState = "idle";
  private nextFrameIndex = 0;
  private pendingRequestId: string | null = null;
  private pendingSinceMs: number | null = null;
  private readonly requestTimeoutMs: number;
  private startedAtMs: number | null = null;
  private pausedAtMs: number | null = null;
  private session = 0;
  private requestSequence = 0;
  private metricsValue: MhrTrajectoryPlaybackMetrics = {
    appliedFrames: 0,
    failedFrames: 0,
    lastSolveResidualRms: null,
    lastRoundTripPositionRmsM: null,
    lastRotationMaxDegrees: null
  };

  constructor(input: {
    frames: TimestampedRigFrame[];
    targetRest: RigSkeleton;
    options: MhrTrajectoryPlaybackOptions;
  }) {
    if (!input || !Array.isArray(input.frames) || input.frames.length === 0) {
      throw new Error("MHR trajectory playback requires at least one frame");
    }
    validateNativeRig(input.targetRest, "rest");
    if (!input.options || typeof input.options.onRequest !== "function") {
      throw new Error("MHR trajectory playback requires an onRequest callback");
    }
    this.targetRest = input.targetRest;
    this.options = input.options;
    this.requestIdPrefix = input.options.requestIdPrefix?.trim() || "mhr-trajectory";
    this.requestTimeoutMs = input.options.requestTimeoutMs ?? 15000;
    if (!Number.isFinite(this.requestTimeoutMs) || this.requestTimeoutMs <= 0) {
      throw new Error("MHR trajectory request timeout must be a positive finite duration");
    }
    this.frames = input.frames.map((frame, index) => {
      if (!frame || !Number.isFinite(frame.timestampMs)) {
        throw new Error(`MHR trajectory frame ${index} has an invalid timestamp`);
      }
      if (index > 0 && frame.timestampMs <= input.frames[index - 1].timestampMs) {
        throw new Error("MHR trajectory timestamps must be strictly increasing");
      }
      validateNativeRig(frame.skeleton, `trajectory frame ${index}`);
      for (let jointIndex = 0; jointIndex < 127; jointIndex++) {
        const rest = this.targetRest.joints[jointIndex];
        const current = frame.skeleton.joints[jointIndex];
        if (!current || current.name !== rest.name || current.parentIndex !== rest.parentIndex) {
          throw new Error("MHR trajectory frame topology must exactly match the reviewed rest rig");
        }
      }
      return {
        timestampMs: frame.timestampMs,
        skeleton: {
          joints: frame.skeleton.joints.map(joint => ({
            name: joint.name,
            parentIndex: joint.parentIndex,
            position: [...joint.position] as [number, number, number],
            quaternion: [...joint.quaternion] as [number, number, number, number],
            scale: [...joint.scale] as [number, number, number]
          }))
        }
      };
    });
  }

  get state(): MhrTrajectoryPlaybackState { return this.stateValue; }
  get currentFrameIndex(): number { return this.pendingRequestId ? this.nextFrameIndex : Math.min(this.nextFrameIndex, this.frames.length - 1); }
  get totalFrames(): number { return this.frames.length; }
  get pendingRequest(): string | null { return this.pendingRequestId; }
  get metrics(): MhrTrajectoryPlaybackMetrics { return { ...this.metricsValue }; }

  start(nowMs: number): void {
    this.assertClock(nowMs);
    if (this.stateValue === "playing" || this.stateValue === "paused") return;
    this.session++;
    this.requestSequence = 0;
    this.nextFrameIndex = 0;
    this.pendingRequestId = null;
    this.pendingSinceMs = null;
    this.startedAtMs = nowMs;
    this.pausedAtMs = null;
    this.metricsValue = {
      appliedFrames: 0, failedFrames: 0,
      lastSolveResidualRms: null,
      lastRoundTripPositionRmsM: null,
      lastRotationMaxDegrees: null
    };
    this.stateValue = "playing";
  }

  pause(nowMs: number): void {
    this.assertClock(nowMs);
    if (this.stateValue !== "playing") return;
    this.pausedAtMs = nowMs;
    this.stateValue = "paused";
  }

  resume(nowMs: number): void {
    this.assertClock(nowMs);
    if (this.stateValue !== "paused" || this.startedAtMs === null || this.pausedAtMs === null) return;
    this.startedAtMs += nowMs - this.pausedAtMs;
    this.pausedAtMs = null;
    this.stateValue = "playing";
  }

  stop(): void {
    const pending = this.pendingRequestId;
    this.session++;
    this.pendingRequestId = null;
    this.pendingSinceMs = null;
    this.pausedAtMs = null;
    this.startedAtMs = null;
    this.stateValue = "stopped";
    if (pending) this.options.onCancelRequest?.(pending);
  }

  cancel(): void { this.stop(); }

  /** Dispatches at most one due frame. Call repeatedly from the host's RAF loop. */
  pump(nowMs: number): boolean {
    this.assertClock(nowMs);
    if (this.stateValue !== "playing" || this.startedAtMs === null) return false;
    if (this.pendingRequestId) {
      if (this.pendingSinceMs !== null && nowMs - this.pendingSinceMs >= this.requestTimeoutMs) {
        this.fail(new Error(`MHR trajectory request timed out after ${this.requestTimeoutMs} ms`));
      }
      return false;
    }
    if (this.nextFrameIndex >= this.frames.length) {
      this.stateValue = "completed";
      return false;
    }
    const frame = this.frames[this.nextFrameIndex];
    const dueAt = this.startedAtMs + frame.timestampMs - this.frames[0].timestampMs;
    if (nowMs < dueAt) return false;

    const requestId = `${this.requestIdPrefix}-s${this.session}-r${++this.requestSequence}`;
    try {
      const request = createMhrNativeSimulationPoseRequestFromRigFrame({
        requestId, frame, targetRest: this.targetRest
      });
      this.pendingRequestId = requestId;
      this.pendingSinceMs = nowMs;
      this.options.onRequest(request, this.nextFrameIndex);
      return true;
    } catch (cause) {
      this.fail(cause instanceof Error ? cause : new Error("MHR trajectory request creation failed"));
      return false;
    }
  }

  /** Returns false for stale/duplicate acknowledgements; only the active ID can advance playback. */
  acknowledge(result: MhrTrajectoryPlaybackResult): boolean {
    if (!result || !this.pendingRequestId || result.requestId !== this.pendingRequestId) return false;
    this.pendingRequestId = null;
    this.pendingSinceMs = null;
    if (result.status === "failed") {
      this.metricsValue.failedFrames++;
      this.fail(new Error(result.detail || "MHR viewport failed to apply a trajectory frame"));
      return true;
    }
    this.metricsValue.appliedFrames++;
    this.metricsValue.lastSolveResidualRms = this.finiteMetric(result.solveResidualRms);
    this.metricsValue.lastRoundTripPositionRmsM = this.finiteMetric(result.roundTripPositionRmsM);
    this.metricsValue.lastRotationMaxDegrees = this.finiteMetric(result.rotationMaxDegrees);
    this.nextFrameIndex++;
    if (this.nextFrameIndex >= this.frames.length) this.stateValue = "completed";
    return true;
  }

  private finiteMetric(value: number | undefined): number | null {
    return value !== undefined && Number.isFinite(value) ? value : null;
  }

  private fail(error: Error): void {
    const pending = this.pendingRequestId;
    this.pendingRequestId = null;
    this.pendingSinceMs = null;
    this.stateValue = "error";
    if (pending) this.options.onCancelRequest?.(pending);
    this.options.onError?.(error);
  }

  private assertClock(nowMs: number): void {
    if (!Number.isFinite(nowMs)) throw new Error("Playback clock must be finite");
  }
}
