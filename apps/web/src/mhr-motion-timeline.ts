export const MHR_IDENTITY_COEFFICIENT_COUNT = 45;
export const MHR_POSE_PARAMETER_COUNT = 204;
export const MHR_FACE_EXPRESSION_COUNT = 72;
export const MHR_MAX_CLIP_DURATION_MS = 10 * 60 * 1000;
export const MHR_MAX_KEYFRAMES = 500;

export type MhrMotionFrame = {
  timeMs: number;
  identityCoeffs: number[];
  modelParameters: number[];
  faceExpressionCoeffs: number[];
};

export type MhrMotionClip = {
  version: 1;
  durationMs: number;
  keyframes: MhrMotionFrame[];
};

export type MhrPoseParameterLimit = {
  bounded: boolean;
  min: number | null;
  max: number | null;
};

export type MhrMotionValidationOptions = {
  identityMin?: number;
  identityMax?: number;
  poseLimits?: MhrPoseParameterLimit[];
  maxDurationMs?: number;
  maxKeyframes?: number;
};

export type MhrMotionSample = {
  timeMs: number;
  identity_coeffs: number[];
  model_parameters: number[];
  face_expr_coeffs: number[];
};

function finiteVector(value: unknown, length: number, label: string): number[] {
  if (!Array.isArray(value) || value.length !== length ||
      !value.every((item) => typeof item === "number" && Number.isFinite(item))) {
    throw new Error(`${label} must contain exactly ${length} finite numbers`);
  }
  return value;
}

/** Validates a complete, self-contained keyframe clip against the active MHR metadata. */
export function validateMhrMotionClip(
  clip: MhrMotionClip,
  options: MhrMotionValidationOptions = {}
): MhrMotionClip {
  const maxDurationMs = options.maxDurationMs ?? MHR_MAX_CLIP_DURATION_MS;
  const maxKeyframes = options.maxKeyframes ?? MHR_MAX_KEYFRAMES;
  const identityMin = options.identityMin ?? -3;
  const identityMax = options.identityMax ?? 3;
  if (!clip || clip.version !== 1) throw new Error("Unsupported MHR motion clip version");
  if (!Number.isFinite(maxDurationMs) || maxDurationMs <= 0 ||
      !Number.isSafeInteger(maxKeyframes) || maxKeyframes < 2) {
    throw new Error("MHR motion validation limits are invalid");
  }
  if (!Number.isFinite(clip.durationMs) || clip.durationMs <= 0 || clip.durationMs > maxDurationMs) {
    throw new Error(`MHR motion duration must be between 0 and ${maxDurationMs} ms`);
  }
  if (!Array.isArray(clip.keyframes) || clip.keyframes.length < 2 || clip.keyframes.length > maxKeyframes) {
    throw new Error(`MHR motion clip must contain between 2 and ${maxKeyframes} keyframes`);
  }
  if (!Number.isFinite(identityMin) || !Number.isFinite(identityMax) || identityMin >= identityMax) {
    throw new Error("MHR identity coefficient limits are invalid");
  }
  if (options.poseLimits && options.poseLimits.length !== MHR_POSE_PARAMETER_COUNT) {
    throw new Error("MHR pose metadata must contain exactly 204 parameter limits");
  }

  let previousTime = -1;
  clip.keyframes.forEach((frame, index) => {
    if (!frame || !Number.isFinite(frame.timeMs) || frame.timeMs < 0 ||
        frame.timeMs > clip.durationMs || frame.timeMs <= previousTime) {
      throw new Error("MHR keyframe timestamps must be finite, strictly increasing and within the clip duration");
    }
    if (index === 0 && frame.timeMs !== 0) {
      throw new Error("MHR motion clip must start with a keyframe at time 0");
    }
    previousTime = frame.timeMs;

    const identity = finiteVector(frame.identityCoeffs, MHR_IDENTITY_COEFFICIENT_COUNT, "MHR identity coefficients");
    const pose = finiteVector(frame.modelParameters, MHR_POSE_PARAMETER_COUNT, "MHR model parameters");
    const expressions = finiteVector(frame.faceExpressionCoeffs, MHR_FACE_EXPRESSION_COUNT, "MHR face expression coefficients");
    if (identity.some((value) => value < identityMin || value > identityMax)) {
      throw new Error("MHR identity coefficient is outside the active model range");
    }
    if (expressions.some((value) => value < -1 || value > 1)) {
      throw new Error("MHR face expression coefficient is outside [-1, 1]");
    }
    if (options.poseLimits) {
      pose.forEach((value, parameterIndex) => {
        const limit = options.poseLimits?.[parameterIndex];
        if (!limit) throw new Error(`Missing MHR pose limit at index ${parameterIndex}`);
        if (!limit.bounded) {
          if (value !== 0) throw new Error(`MHR pose parameter ${parameterIndex} has no explicit range; non-zero animation is disabled`);
          return;
        }
        if (typeof limit.min !== "number" || typeof limit.max !== "number" ||
            !Number.isFinite(limit.min) || !Number.isFinite(limit.max) || limit.min > limit.max) {
          throw new Error(`MHR pose parameter ${parameterIndex} has invalid explicit limits`);
        }
        if (value < limit.min || value > limit.max) {
          throw new Error(`MHR pose parameter ${parameterIndex} is outside its explicit MHR range`);
        }
      });
    }
  });
  if (clip.keyframes[clip.keyframes.length - 1].timeMs > clip.durationMs) {
    throw new Error("MHR final keyframe exceeds clip duration");
  }
  return clip;
}

function interpolateVector(left: number[], right: number[], amount: number): number[] {
  return left.map((value, index) => value + (right[index] - value) * amount);
}

/** Samples complete coefficient vectors with linear interpolation and endpoint clamping. */
export function sampleMhrMotionClip(clip: MhrMotionClip, timeMs: number): MhrMotionSample {
  if (!Number.isFinite(timeMs)) throw new Error("MHR motion sample time must be finite");
  const frames = clip.keyframes;
  const time = Math.max(0, Math.min(clip.durationMs, timeMs));
  if (time <= frames[0].timeMs) {
    const frame = frames[0];
    return { timeMs: time, identity_coeffs: [...frame.identityCoeffs],
      model_parameters: [...frame.modelParameters], face_expr_coeffs: [...frame.faceExpressionCoeffs] };
  }
  let rightIndex = frames.findIndex((frame) => frame.timeMs >= time);
  if (rightIndex < 0) rightIndex = frames.length - 1;
  const right = frames[rightIndex];
  const left = frames[Math.max(0, rightIndex - 1)];
  if (right.timeMs === left.timeMs || time >= right.timeMs) {
    return { timeMs: time, identity_coeffs: [...right.identityCoeffs],
      model_parameters: [...right.modelParameters], face_expr_coeffs: [...right.faceExpressionCoeffs] };
  }
  const amount = (time - left.timeMs) / (right.timeMs - left.timeMs);
  return {
    timeMs: time,
    identity_coeffs: interpolateVector(left.identityCoeffs, right.identityCoeffs, amount),
    model_parameters: interpolateVector(left.modelParameters, right.modelParameters, amount),
    face_expr_coeffs: interpolateVector(left.faceExpressionCoeffs, right.faceExpressionCoeffs, amount)
  };
}

export type MhrMotionPlaybackState = "stopped" | "playing" | "paused";
export type MhrMotionScheduler = {
  requestFrame: (callback: (timestampMs: number) => void) => number;
  cancelFrame: (handle: number) => void;
  now: () => number;
};

/**
 * Plays a validated clip without a request backlog. If inference is still running,
 * elapsed time advances but intermediate frames are dropped; only the latest sample
 * is considered on a later scheduler tick.
 */
export class MhrMotionPlaybackController {
  private currentState: MhrMotionPlaybackState = "stopped";
  private frameHandle: number | null = null;
  private activeRequest: AbortController | null = null;
  private generation = 0;
  private startedAt = 0;
  private elapsedBeforeStart = 0;
  private lastDispatchAt = -Infinity;

  constructor(
    readonly clip: MhrMotionClip,
    readonly onFrame: (sample: MhrMotionSample, signal: AbortSignal) => Promise<void>,
    readonly scheduler: MhrMotionScheduler,
    readonly options: {
      minDispatchIntervalMs?: number;
      onError?: (error: unknown) => void;
      onComplete?: () => void;
    } = {}
  ) {
    if (!clip || typeof onFrame !== "function" || !scheduler ||
        typeof scheduler.requestFrame !== "function" ||
        typeof scheduler.cancelFrame !== "function" || typeof scheduler.now !== "function") {
      throw new Error("MHR motion playback requires a clip, frame callback and scheduler");
    }
    const interval = options.minDispatchIntervalMs ?? 80;
    if (!Number.isFinite(interval) || interval < 0) throw new Error("MHR dispatch interval must be non-negative");
  }

  get state(): MhrMotionPlaybackState { return this.currentState; }
  get elapsedMs(): number {
    return this.currentState === "playing"
      ? Math.min(this.clip.durationMs, this.elapsedBeforeStart + Math.max(0, this.scheduler.now() - this.startedAt))
      : this.elapsedBeforeStart;
  }

  play(): boolean {
    if (this.currentState === "playing") return false;
    if (this.elapsedBeforeStart >= this.clip.durationMs) {
      this.elapsedBeforeStart = 0;
      // A completed run must not throttle the first frame of the next run.
      this.lastDispatchAt = -Infinity;
    }
    const startTimestamp = this.scheduler.now();
    if (!Number.isFinite(startTimestamp)) {
      this.stop();
      this.reportError(new Error("MHR scheduler clock must return a finite timestamp"));
      return false;
    }
    this.startedAt = startTimestamp;
    this.currentState = "playing";
    this.generation += 1;
    return this.schedule(this.generation);
  }

  pause(): void {
    if (this.currentState !== "playing") return;
    const pauseTimestamp = this.scheduler.now();
    const elapsed = this.elapsedBeforeStart + Math.max(0, pauseTimestamp - this.startedAt);
    if (!Number.isFinite(pauseTimestamp) || !Number.isFinite(elapsed)) {
      this.stop();
      this.reportError(new Error("MHR scheduler clock must return a finite timestamp"));
      return;
    }
    this.elapsedBeforeStart = Math.min(this.clip.durationMs, elapsed);
    this.currentState = "paused";
    this.cancelScheduledFrame();
    this.generation += 1;
    this.activeRequest?.abort();
  }

  stop(): void {
    this.cancelScheduledFrame();
    this.generation += 1;
    this.activeRequest?.abort();
    this.elapsedBeforeStart = 0;
    this.currentState = "stopped";
  }

  dispose(): void { this.stop(); }

  private reportError(error: unknown): void {
    try {
      this.options.onError?.(error);
    } catch {
      // Observer callbacks must never interrupt playback cleanup.
    }
  }

  private cancelScheduledFrame(): void {
    const handle = this.frameHandle;
    this.frameHandle = null;
    if (handle === null) return;
    try {
      this.scheduler.cancelFrame(handle);
    } catch (error) {
      this.reportError(error);
    }
  }

  private schedule(generation: number): boolean {
    try {
      this.frameHandle = this.scheduler.requestFrame(() => {
        this.frameHandle = null;
        void this.tick(generation);
      });
      return true;
    } catch (error) {
      this.stop();
      this.reportError(error);
      return false;
    }
  }

  private async tick(generation: number): Promise<void> {
    if (generation !== this.generation || this.currentState !== "playing") return;
    const dispatchTimestamp = this.scheduler.now();
    if (!Number.isFinite(dispatchTimestamp)) {
      this.stop();
      this.reportError(new Error("MHR scheduler clock must return a finite timestamp"));
      return;
    }
    const elapsed = this.elapsedMs;
    const isFinalSample = elapsed >= this.clip.durationMs;
    const interval = this.options.minDispatchIntervalMs ?? 80;
    let appliedFinalSample = false;
    if (!this.activeRequest && (isFinalSample || dispatchTimestamp - this.lastDispatchAt >= interval)) {
      const request = new AbortController();
      this.activeRequest = request;
      this.lastDispatchAt = dispatchTimestamp;
      const sample = sampleMhrMotionClip(this.clip, isFinalSample ? this.clip.durationMs : elapsed);
      try {
        await this.onFrame(sample, request.signal);
        appliedFinalSample = isFinalSample && !request.signal.aborted;
      } catch (error) {
        if (!request.signal.aborted) {
          this.stop();
          this.reportError(error);
        }
      } finally {
        if (this.activeRequest === request) this.activeRequest = null;
      }
    }
    if (generation !== this.generation || this.currentState !== "playing") return;
    if (this.elapsedMs >= this.clip.durationMs && appliedFinalSample) {
      this.elapsedBeforeStart = this.clip.durationMs;
      this.currentState = "stopped";
      this.cancelScheduledFrame();
      try {
        this.options.onComplete?.();
      } catch (error) {
        this.reportError(error);
      }
      return;
    }
    this.schedule(generation);
  }
}
