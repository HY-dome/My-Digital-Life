import { describe, expect, it } from "vitest";
import { assertMhrRuntimeReady } from "./mhr-runtime-health";

describe("MHR runtime health contract", () => {
  it("accepts only an explicitly ready runtime", () => {
    expect(() => assertMhrRuntimeReady({
      status: "ready",
      ready: true,
      error: undefined
    })).not.toThrow();
  });

  it("reports missing assets with the server diagnostic", () => {
    expect(() => assertMhrRuntimeReady({
      status: "unavailable",
      ready: false,
      error: {
        code: "missing_or_empty_assets",
        message: "Missing rig.npz and lod1.npz under $MHR_MODEL_DIR"
      }
    })).toThrow(/missing_or_empty_assets.*rig\.npz/);
  });

  it("reports missing native dependencies distinctly", () => {
    expect(() => assertMhrRuntimeReady({
      status: "unavailable",
      ready: false,
      error: {
        code: "missing_runtime_dependency",
        message: "No module named pymomentum"
      }
    })).toThrow(/missing_runtime_dependency.*pymomentum/);
  });

  it("does not accept loading or legacy responses without ready=true", () => {
    expect(() => assertMhrRuntimeReady({ status: "loading", ready: false }))
      .toThrow(/not_ready.*loading/);
    expect(() => assertMhrRuntimeReady({ status: "ready" }))
      .toThrow(/not_ready.*ready/);
  });

  it("handles malformed health payloads without throwing a type error", () => {
    expect(() => assertMhrRuntimeReady({}))
      .toThrow(/not_ready.*invalid/);
    expect(() => assertMhrRuntimeReady(null))
      .toThrow(/not_ready.*invalid/);
    expect(() => assertMhrRuntimeReady("not-json"))
      .toThrow(/not_ready.*invalid/);
  });
});
