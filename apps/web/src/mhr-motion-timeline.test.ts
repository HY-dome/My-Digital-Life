import { describe, expect, it, vi } from "vitest";
import {
  MhrMotionPlaybackController,
  sampleMhrMotionClip,
  validateMhrMotionClip,
  type MhrMotionClip,
  type MhrMotionScheduler,
  type MhrPoseParameterLimit
} from "./mhr-motion-timeline";

const frame = (timeMs: number, identity = 0, pose = 0, expression = 0) => ({
  timeMs,
  identityCoeffs: Array(45).fill(identity),
  modelParameters: Array(204).fill(pose),
  faceExpressionCoeffs: Array(72).fill(expression)
});
const clip: MhrMotionClip = { version: 1, durationMs: 1000, keyframes: [frame(0), frame(1000, 1, 0.5, -1)] };
const boundedLimits: MhrPoseParameterLimit[] = Array.from({ length: 204 }, () => ({ bounded: true, min: -1, max: 1 }));

describe("MHR motion timeline", () => {
  it("validates complete coefficient vectors against explicit metadata", () => {
    expect(validateMhrMotionClip(clip, { poseLimits: boundedLimits })).toBe(clip);
  });

  it("requires a zero-time first keyframe and strictly increasing timestamps", () => {
    expect(() => validateMhrMotionClip({ ...clip, keyframes: [frame(1), frame(1000)] })).toThrow(/time 0/);
    expect(() => validateMhrMotionClip({ ...clip, keyframes: [frame(0), frame(0)] })).toThrow(/strictly increasing/);
  });

  it("rejects malformed dimensions, non-finite values and out-of-range coefficients", () => {
    expect(() => validateMhrMotionClip({ ...clip, keyframes: [ { ...frame(0), identityCoeffs: [0] }, frame(1000) ] })).toThrow(/45 finite numbers/);
    expect(() => validateMhrMotionClip({ ...clip, keyframes: [frame(0, Number.NaN), frame(1000)] })).toThrow(/45 finite numbers/);
    expect(() => validateMhrMotionClip({ ...clip, keyframes: [frame(0), frame(1000, 4)] })).toThrow(/identity coefficient/);
    expect(() => validateMhrMotionClip({ ...clip, keyframes: [frame(0), frame(1000, 0, 0, 1.1)] })).toThrow(/expression coefficient/);
  });

  it("does not animate pose parameters without explicit MHR limits", () => {
    const limits = [...boundedLimits];
    limits[7] = { bounded: false, min: null, max: null };
    const unsafe = { ...clip, keyframes: [frame(0), { ...frame(1000), modelParameters: Array(204).fill(0).map((value, index) => index === 7 ? 0.1 : value) }] };
    expect(() => validateMhrMotionClip(unsafe, { poseLimits: limits })).toThrow(/no explicit range/);
    const safeClip = { ...clip, keyframes: [frame(0), frame(1000, 1, 0, -1)] };
    expect(validateMhrMotionClip(safeClip, { poseLimits: limits })).toBe(safeClip);
  });

  it("interpolates all three coefficient groups and clamps at clip boundaries", () => {
    const middle = sampleMhrMotionClip(clip, 500);
    expect(middle.identity_coeffs[0]).toBeCloseTo(0.5);
    expect(middle.model_parameters[0]).toBeCloseTo(0.25);
    expect(middle.face_expr_coeffs[0]).toBeCloseTo(-0.5);
    expect(sampleMhrMotionClip(clip, -10).identity_coeffs[0]).toBe(0);
    expect(sampleMhrMotionClip(clip, 2000).identity_coeffs[0]).toBe(1);
  });

  it("drops overdue frames instead of creating an inference backlog", async () => {
    let now = 0;
    const callbacks: Array<(timestamp: number) => void> = [];
    let nextId = 0;
    const scheduler: MhrMotionScheduler = {
      now: () => now,
      requestFrame: (next) => { callbacks.push(next); return ++nextId; },
      cancelFrame: () => { callbacks.length = 0; }
    };
    let finish!: () => void;
    const onFrame = vi.fn(() => new Promise<void>((resolve) => { finish = resolve; }));
    const playback = new MhrMotionPlaybackController(clip, onFrame, scheduler, { minDispatchIntervalMs: 0 });
    playback.play();
    const firstTick = callbacks.shift();
    now = 16;
    firstTick?.(now);
    await Promise.resolve();
    expect(onFrame).toHaveBeenCalledTimes(1);
    const nextTick = callbacks.shift();
    now = 32;
    nextTick?.(now);
    await Promise.resolve();
    expect(onFrame).toHaveBeenCalledTimes(1);
    finish();
    await Promise.resolve();
    await Promise.resolve();
    expect(callbacks.length).toBeGreaterThan(0);
    playback.stop();
    expect(playback.state).toBe("stopped");
  });

  it("does not overlap inference when resumed before an aborted request settles", async () => {
    let now = 0;
    const callbacks: Array<(timestamp: number) => void> = [];
    const scheduler: MhrMotionScheduler = {
      now: () => now,
      requestFrame: (next) => { callbacks.push(next); return callbacks.length; },
      cancelFrame: () => { callbacks.length = 0; }
    };
    let finishFirst!: () => void;
    let calls = 0;
    const onFrame = vi.fn(() => {
      calls += 1;
      if (calls === 1) return new Promise<void>((resolve) => { finishFirst = resolve; });
      return Promise.resolve();
    });
    const playback = new MhrMotionPlaybackController(clip, onFrame, scheduler, { minDispatchIntervalMs: 0 });
    playback.play();
    now = 10;
    callbacks.shift()?.(now);
    await Promise.resolve();
    expect(calls).toBe(1);

    playback.pause();
    playback.play();
    now = 20;
    callbacks.shift()?.(now);
    await Promise.resolve();
    expect(calls).toBe(1);

    finishFirst();
    await Promise.resolve();
    await Promise.resolve();
    now = 30;
    callbacks.shift()?.(now);
    await Promise.resolve();
    expect(calls).toBe(2);
    playback.stop();
  });

  it("pauses and aborts the active frame request", async () => {
    let now = 0;
    const callbacks: Array<(timestamp: number) => void> = [];
    const scheduler: MhrMotionScheduler = {
      now: () => now,
      requestFrame: (next) => { callbacks.push(next); return callbacks.length; },
      cancelFrame: () => { callbacks.length = 0; }
    };
    let signal: AbortSignal | undefined;
    const playback = new MhrMotionPlaybackController(clip, async (_sample, abortSignal) => {
      signal = abortSignal;
      await new Promise<void>(() => undefined);
    }, scheduler);
    playback.play();
    const tick = callbacks.shift();
    now = 10;
    tick?.(now);
    await Promise.resolve();
    playback.pause();
    expect(playback.state).toBe("paused");
    expect(signal?.aborted).toBe(true);
  });
  it("applies the final sample before reporting playback completion", async () => {
    let now = 0;
    const callbacks: Array<(timestamp: number) => void> = [];
    const scheduler: MhrMotionScheduler = {
      now: () => now,
      requestFrame: (next) => { callbacks.push(next); return callbacks.length; },
      cancelFrame: () => { callbacks.length = 0; }
    };
    let finishFinal!: () => void;
    const appliedTimes: number[] = [];
    let completed = false;
    const playback = new MhrMotionPlaybackController(
      clip,
      async (sample) => {
        appliedTimes.push(sample.timeMs);
        if (sample.timeMs === clip.durationMs) {
          await new Promise<void>((resolve) => { finishFinal = resolve; });
        }
      },
      scheduler,
      { minDispatchIntervalMs: 5000, onComplete: () => { completed = true; } }
    );

    playback.play();
    now = 100;
    callbacks.shift()?.(now);
    await Promise.resolve();
    await Promise.resolve();
    expect(appliedTimes).toEqual([100]);

    now = clip.durationMs;
    callbacks.shift()?.(now);
    await Promise.resolve();
    expect(appliedTimes).toEqual([100, clip.durationMs]);
    expect(completed).toBe(false);
    expect(playback.state).toBe("playing");

    finishFinal();
    await Promise.resolve();
    await Promise.resolve();
    expect(completed).toBe(true);
    expect(playback.state).toBe("stopped");
    expect(playback.elapsedMs).toBe(clip.durationMs);
  });

  it("still dispatches the final sample when an earlier inference crosses the clip end", async () => {
    let now = 0;
    const callbacks: Array<(timestamp: number) => void> = [];
    const scheduler: MhrMotionScheduler = {
      now: () => now,
      requestFrame: (next) => { callbacks.push(next); return callbacks.length; },
      cancelFrame: () => { callbacks.length = 0; }
    };
    let finishFirst!: () => void;
    let finishFinal!: () => void;
    const appliedTimes: number[] = [];
    let completed = false;
    const playback = new MhrMotionPlaybackController(
      clip,
      async (sample) => {
        appliedTimes.push(sample.timeMs);
        if (appliedTimes.length === 1) {
          await new Promise<void>((resolve) => { finishFirst = resolve; });
        } else if (sample.timeMs === clip.durationMs) {
          await new Promise<void>((resolve) => { finishFinal = resolve; });
        }
      },
      scheduler,
      { minDispatchIntervalMs: 0, onComplete: () => { completed = true; } }
    );

    playback.play();
    now = 100;
    callbacks.shift()?.(now);
    await Promise.resolve();
    now = clip.durationMs;
    finishFirst();
    await Promise.resolve();
    await Promise.resolve();
    expect(completed).toBe(false);
    expect(callbacks.length).toBeGreaterThan(0);

    callbacks.shift()?.(now);
    await Promise.resolve();
    expect(appliedTimes).toEqual([100, clip.durationMs]);
    expect(completed).toBe(false);
    finishFinal();
    await Promise.resolve();
    await Promise.resolve();
    expect(completed).toBe(true);
  });

  it("does not report completion when applying the final sample fails", async () => {
    let now = 0;
    const callbacks: Array<(timestamp: number) => void> = [];
    const scheduler: MhrMotionScheduler = {
      now: () => now,
      requestFrame: (next) => { callbacks.push(next); return callbacks.length; },
      cancelFrame: () => { callbacks.length = 0; }
    };
    let failed = false;
    let completed = false;
    const playback = new MhrMotionPlaybackController(
      clip,
      async () => { throw new Error("final deform failed"); },
      scheduler,
      { minDispatchIntervalMs: 0, onError: () => { failed = true; }, onComplete: () => { completed = true; } }
    );
    playback.play();
    now = clip.durationMs;
    callbacks.shift()?.(now);
    await Promise.resolve();
    await Promise.resolve();
    expect(failed).toBe(true);
    expect(completed).toBe(false);
    expect(playback.state).toBe("stopped");
  });


  it("stops cleanly and reports an error when the animation scheduler cannot queue a frame", () => {
    let reported: unknown;
    const scheduler: MhrMotionScheduler = {
      now: () => 0,
      requestFrame: () => { throw new Error("animation scheduler unavailable"); },
      cancelFrame: () => undefined
    };
    const playback = new MhrMotionPlaybackController(clip, async () => undefined, scheduler, {
      onError: (error) => { reported = error; }
    });
    expect(playback.play()).toBe(false);
    expect(playback.state).toBe("stopped");
    expect(reported).toBeInstanceOf(Error);
    expect((reported as Error).message).toBe("animation scheduler unavailable");
  });

  it("stops and aborts in-flight inference when the playback clock becomes invalid", async () => {
    let now = 0;
    const callbacks: Array<(timestamp: number) => void> = [];
    const scheduler: MhrMotionScheduler = {
      now: () => now,
      requestFrame: (next) => { callbacks.push(next); return callbacks.length; },
      cancelFrame: () => { callbacks.length = 0; }
    };
    let signal: AbortSignal | undefined;
    let reported: unknown;
    const playback = new MhrMotionPlaybackController(
      clip,
      async (_sample, abortSignal) => {
        signal = abortSignal;
        await new Promise<void>(() => undefined);
      },
      scheduler,
      { onError: (error) => { reported = error; } }
    );
    expect(playback.play()).toBe(true);
    now = 10;
    callbacks.shift()?.(now);
    await Promise.resolve();
    expect(signal?.aborted).toBe(false);

    now = Number.NaN;
    playback.pause();
    expect(playback.state).toBe("stopped");
    expect(signal?.aborted).toBe(true);
    expect(reported).toBeInstanceOf(Error);
    expect((reported as Error).message).toMatch(/finite timestamp/);
  });


  it("does not complete or reschedule after stop aborts an in-flight frame", async () => {
    let now = 0;
    const callbacks: Array<(timestamp: number) => void> = [];
    const scheduler: MhrMotionScheduler = {
      now: () => now,
      requestFrame: (next) => { callbacks.push(next); return callbacks.length; },
      cancelFrame: () => { callbacks.length = 0; }
    };
    let finishFrame!: () => void;
    let signal: AbortSignal | undefined;
    const onComplete = vi.fn();
    const onFrame = vi.fn(async (_sample, abortSignal: AbortSignal) => {
      signal = abortSignal;
      await new Promise<void>((resolve) => { finishFrame = resolve; });
    });
    const playback = new MhrMotionPlaybackController(clip, onFrame, scheduler, {
      minDispatchIntervalMs: 0,
      onComplete
    });

    expect(playback.play()).toBe(true);
    now = 100;
    callbacks.shift()?.(now);
    await Promise.resolve();
    expect(onFrame).toHaveBeenCalledTimes(1);
    expect(signal?.aborted).toBe(false);

    playback.stop();
    expect(signal?.aborted).toBe(true);
    expect(playback.state).toBe("stopped");
    expect(callbacks).toHaveLength(0);

    finishFrame();
    await Promise.resolve();
    await Promise.resolve();
    expect(playback.state).toBe("stopped");
    expect(callbacks).toHaveLength(0);
    expect(onComplete).not.toHaveBeenCalled();
  });

  it("restarts a completed clip from its beginning and completes each run once", async () => {
    let now = 0;
    const callbacks: Array<(timestamp: number) => void> = [];
    const scheduler: MhrMotionScheduler = {
      now: () => now,
      requestFrame: (next) => { callbacks.push(next); return callbacks.length; },
      cancelFrame: () => { callbacks.length = 0; }
    };
    const appliedTimes: number[] = [];
    const onComplete = vi.fn();
    const playback = new MhrMotionPlaybackController(
      clip,
      async (sample) => { appliedTimes.push(sample.timeMs); },
      scheduler,
      { onComplete }
    );

    expect(playback.play()).toBe(true);
    now = clip.durationMs;
    callbacks.shift()?.(now);
    await Promise.resolve();
    await Promise.resolve();
    expect(appliedTimes).toEqual([clip.durationMs]);
    expect(onComplete).toHaveBeenCalledTimes(1);
    expect(playback.state).toBe("stopped");
    expect(playback.elapsedMs).toBe(clip.durationMs);

    expect(playback.play()).toBe(true);
    expect(playback.elapsedMs).toBe(0);
    callbacks.shift()?.(now);
    await Promise.resolve();
    await Promise.resolve();
    expect(appliedTimes).toEqual([clip.durationMs, 0]);
    expect(onComplete).toHaveBeenCalledTimes(1);
    playback.stop();
  });

});
