import { describe, expect, it, vi } from "vitest";
import { advanceHumanViewportFrame, applyHumanViewportSafetyCommand } from "./human-viewport-runtime";

describe("advanceHumanViewportFrame", () => {
  it("advances GLTF animation before applying the runtime pose", () => {
    const calls: string[] = [];
    const adapter = { update: vi.fn(() => calls.push("animation")) };
    const runtime = { apply: vi.fn((timestamp: number) => calls.push(`pose:${timestamp}`)) };
    advanceHumanViewportFrame(adapter as never, runtime as never, 1 / 60, 1234);
    expect(calls).toEqual(["animation", "pose:1234"]);
  });

  it("keeps the normal GLTF render path when no runtime controller is supplied", () => {
    const adapter = { update: vi.fn() };
    advanceHumanViewportFrame(adapter as never, null, 1 / 30, 900);
    expect(adapter.update).toHaveBeenCalledWith(1 / 30);
  });
});

describe("applyHumanViewportSafetyCommand", () => {
  it("pauses both GLTF animation and MHR frame runtime", () => {
    const adapter = { setTimeScale: vi.fn(), stopAnimation: vi.fn() };
    const runtime = { pause: vi.fn(), stop: vi.fn() };
    expect(applyHumanViewportSafetyCommand(adapter as never, runtime as never, "PAUSE")).toBe(true);
    expect(adapter.setTimeScale).toHaveBeenCalledWith(0);
    expect(runtime.pause).toHaveBeenCalledOnce();
    expect(runtime.stop).not.toHaveBeenCalled();
  });

  it("stops both GLTF animation and MHR runtime", () => {
    const adapter = { setTimeScale: vi.fn(), stopAnimation: vi.fn() };
    const runtime = { pause: vi.fn(), stop: vi.fn() };
    expect(applyHumanViewportSafetyCommand(adapter as never, runtime as never, "STOP")).toBe(true);
    expect(adapter.stopAnimation).toHaveBeenCalledOnce();
    expect(runtime.stop).toHaveBeenCalledOnce();
    expect(runtime.pause).not.toHaveBeenCalled();
  });

  it("does not issue runtime commands when the adapter is unavailable", () => {
    const runtime = { pause: vi.fn(), stop: vi.fn() };
    expect(applyHumanViewportSafetyCommand(null, runtime as never, "STOP")).toBe(false);
    expect(runtime.stop).not.toHaveBeenCalled();
  });
});
