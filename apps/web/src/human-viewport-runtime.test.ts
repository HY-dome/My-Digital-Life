import { describe, expect, it, vi } from "vitest";
import { advanceHumanViewportFrame } from "./human-viewport-runtime";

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
