import { describe, expect, it, vi } from "vitest";
import {
  MhrMotionPlaybackController,
  type MhrMotionClip,
  type MhrMotionScheduler
} from "./mhr-motion-timeline";

const makeFrame = (timeMs: number, identity = 0) => ({
  timeMs,
  identityCoeffs: Array(45).fill(identity),
  modelParameters: Array(204).fill(0),
  faceExpressionCoeffs: Array(72).fill(0)
});

const clip: MhrMotionClip = {
  version: 1,
  durationMs: 1000,
  keyframes: [makeFrame(0), makeFrame(1000, 1)]
};

describe("MHR motion scheduler clock", () => {
  it("uses scheduler.now rather than a potentially different animation callback time origin", async () => {
    let now = 0;
    const callbacks: Array<(timestampMs: number) => void> = [];
    const scheduler: MhrMotionScheduler = {
      now: () => now,
      requestFrame: (callback) => {
        callbacks.push(callback);
        return callbacks.length;
      },
      cancelFrame: () => {
        callbacks.length = 0;
      }
    };
    const onFrame = vi.fn(async () => undefined);
    const playback = new MhrMotionPlaybackController(clip, onFrame, scheduler, {
      minDispatchIntervalMs: 80
    });

    playback.play();
    const firstTick = callbacks.shift();
    now = 0;
    firstTick?.(50_000);
    await Promise.resolve();
    await Promise.resolve();
    expect(onFrame).toHaveBeenCalledTimes(1);

    const secondTick = callbacks.shift();
    now = 100;
    secondTick?.(50_001);
    await Promise.resolve();
    await Promise.resolve();

    // 100 ms elapsed in scheduler.now's clock, even though callback timestamps
    // differ by only 1 ms. The second frame must therefore be dispatched.
    expect(onFrame).toHaveBeenCalledTimes(2);
    playback.stop();
  });

  it("reports frame-cancellation errors without interrupting pause cleanup", () => {
    const failure = new Error("cancelAnimationFrame failed");
    const callbacks: Array<(timestampMs: number) => void> = [];
    const scheduler: MhrMotionScheduler = {
      now: () => 100,
      requestFrame: (callback) => {
        callbacks.push(callback);
        return callbacks.length;
      },
      cancelFrame: () => {
        throw failure;
      }
    };
    const onError = vi.fn();
    const onFrame = vi.fn(async () => undefined);
    const playback = new MhrMotionPlaybackController(clip, onFrame, scheduler, { onError });

    expect(playback.play()).toBe(true);
    playback.pause();

    expect(playback.state).toBe("paused");
    expect(onFrame).not.toHaveBeenCalled();
    expect(onError).toHaveBeenCalledWith(failure);
  });

  it("aborts in-flight inference when paused", async () => {
    const callbacks: Array<(timestampMs: number) => void> = [];
    const scheduler: MhrMotionScheduler = {
      now: () => 100,
      requestFrame: (callback) => {
        callbacks.push(callback);
        return callbacks.length;
      },
      cancelFrame: () => undefined
    };
    const activeSignal: { current: AbortSignal | null } = { current: null };
    const onFrame = vi.fn((_sample, signal: AbortSignal) => {
      activeSignal.current = signal;
      return new Promise<void>((resolve) => {
        signal.addEventListener("abort", () => resolve(), { once: true });
      });
    });
    const playback = new MhrMotionPlaybackController(clip, onFrame, scheduler);

    expect(playback.play()).toBe(true);
    callbacks.shift()?.(0);
    await Promise.resolve();
    expect(activeSignal.current).not.toBeNull();

    playback.pause();

    expect(playback.state).toBe("paused");
    expect(activeSignal.current?.aborted).toBe(true);
  });

  it("stops and reports an error when requesting the first animation frame throws", () => {
    const failure = new Error("requestAnimationFrame unavailable");
    const scheduler: MhrMotionScheduler = {
      now: () => 0,
      requestFrame: () => {
        throw failure;
      },
      cancelFrame: () => undefined
    };
    const onError = vi.fn();
    const onFrame = vi.fn(async () => undefined);
    const playback = new MhrMotionPlaybackController(clip, onFrame, scheduler, { onError });

    expect(playback.play()).toBe(false);
    expect(playback.state).toBe("stopped");
    expect(onFrame).not.toHaveBeenCalled();
    expect(onError).toHaveBeenCalledWith(failure);
  });

  it("refuses to start when the scheduler clock is non-finite", () => {
    const callbacks: Array<(timestampMs: number) => void> = [];
    const scheduler: MhrMotionScheduler = {
      now: () => Number.NaN,
      requestFrame: (callback) => {
        callbacks.push(callback);
        return callbacks.length;
      },
      cancelFrame: () => {
        callbacks.length = 0;
      }
    };
    const onError = vi.fn();
    const onFrame = vi.fn(async () => undefined);
    const playback = new MhrMotionPlaybackController(clip, onFrame, scheduler, { onError });

    expect(playback.play()).toBe(false);
    expect(playback.state).toBe("stopped");
    expect(callbacks).toHaveLength(0);
    expect(onFrame).not.toHaveBeenCalled();
    expect(onError).toHaveBeenCalledWith(expect.objectContaining({
      message: "MHR scheduler clock must return a finite timestamp"
    }));
  });

  it("stops rather than storing an invalid elapsed time when the clock fails during pause", () => {
    let now = 100;
    const callbacks: Array<(timestampMs: number) => void> = [];
    const scheduler: MhrMotionScheduler = {
      now: () => now,
      requestFrame: (callback) => {
        callbacks.push(callback);
        return callbacks.length;
      },
      cancelFrame: () => {
        callbacks.length = 0;
      }
    };
    const onError = vi.fn();
    const onFrame = vi.fn(async () => undefined);
    const playback = new MhrMotionPlaybackController(clip, onFrame, scheduler, { onError });

    expect(playback.play()).toBe(true);
    now = Number.NaN;
    playback.pause();

    expect(playback.state).toBe("stopped");
    expect(playback.elapsedMs).toBe(0);
    expect(callbacks).toHaveLength(0);
    expect(onError).toHaveBeenCalledWith(expect.objectContaining({
      message: "MHR scheduler clock must return a finite timestamp"
    }));
  });

  it("stops safely and reports an invalid scheduler clock", async () => {
    const callbacks: Array<(timestampMs: number) => void> = [];
    const scheduler: MhrMotionScheduler = {
      now: () => Number.NaN,
      requestFrame: (callback) => {
        callbacks.push(callback);
        return callbacks.length;
      },
      cancelFrame: () => {
        callbacks.length = 0;
      }
    };
    const onError = vi.fn();
    const onFrame = vi.fn(async () => undefined);
    const playback = new MhrMotionPlaybackController(clip, onFrame, scheduler, { onError });

    playback.play();
    callbacks.shift()?.(0);
    await Promise.resolve();

    expect(playback.state).toBe("stopped");
    expect(onFrame).not.toHaveBeenCalled();
    expect(onError).toHaveBeenCalledWith(expect.objectContaining({
      message: "MHR scheduler clock must return a finite timestamp"
    }));
  });
});
