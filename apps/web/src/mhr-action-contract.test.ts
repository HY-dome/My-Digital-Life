import { describe, expect, it } from "vitest";
import {
  resolveMhrActionBinding,
  type MhrActionBinding,
  type MhrActionRuntimeMetadata
} from "./mhr-action-contract";
import type { MhrMotionClip } from "./mhr-motion-timeline";

const frame = (timeMs: number, pose = 0) => ({
  timeMs,
  identityCoeffs: Array(45).fill(0),
  modelParameters: Array(204).fill(pose),
  faceExpressionCoeffs: Array(72).fill(0)
});
const clip: MhrMotionClip = { version: 1, durationMs: 1000, keyframes: [frame(0), frame(1000, 0.2)] };
const metadata: MhrActionRuntimeMetadata = {
  modelFamily: "MHR test fixture",
  identityMin: -3,
  identityMax: 3,
  poseLimits: Array.from({ length: 204 }, () => ({ bounded: true, min: -1, max: 1 }))
};
const binding: MhrActionBinding = {
  action: "WAVE",
  clipId: "fixture-wave-001",
  modelFamily: metadata.modelFamily,
  source: "runtime-capture",
  loop: "once",
  returnToIdle: true,
  semanticReview: {
    status: "human-reviewed",
    reviewer: "test-curator",
    reviewedAt: "2026-12-25T00:00:00.000Z",
    notes: "Synthetic test fixture; semantic label is explicitly human-attested for contract testing."
  },
  clip
};

describe("MHR action binding contract", () => {
  it("does not infer or invent an action clip when no binding exists", () => {
    expect(resolveMhrActionBinding("WALK", {}, metadata)).toMatchObject({
      available: false, reason: "missing-binding"
    });
  });

  it("rejects safety controls and unknown commands as non-clip actions", () => {
    expect(resolveMhrActionBinding("STOP", {}, metadata)).toMatchObject({
      available: false, reason: "unsupported-action"
    });
  });

  it("rejects malformed runtime metadata and null bindings without throwing", () => {
    expect(resolveMhrActionBinding("WAVE", {}, {
      ...metadata, poseLimits: []
    })).toMatchObject({ available: false, reason: "invalid-runtime-metadata" });
    expect(resolveMhrActionBinding("WAVE", {
      WAVE: null as unknown as MhrActionBinding
    }, metadata)).toMatchObject({ available: false, reason: "invalid-binding" });
  });

  it("requires the binding action and model family to match", () => {
    expect(resolveMhrActionBinding("WALK", { WALK: binding }, metadata)).toMatchObject({
      available: false, reason: "invalid-binding"
    });
    expect(resolveMhrActionBinding("WAVE", {
      WAVE: { ...binding, modelFamily: "another model" }
    }, metadata)).toMatchObject({ available: false, reason: "model-family-mismatch" });
  });

  it("rejects malformed binding metadata without throwing", () => {
    const malformed = { ...binding, clipId: null } as unknown as MhrActionBinding;
    expect(resolveMhrActionBinding("WAVE", { WAVE: malformed }, metadata)).toMatchObject({
      available: false, reason: "invalid-binding"
    });
  });

  it("requires an explicit human semantic review record", () => {
    const unreviewed = { ...binding, semanticReview: undefined } as unknown as MhrActionBinding;
    expect(resolveMhrActionBinding("WAVE", { WAVE: unreviewed }, metadata)).toMatchObject({
      available: false, reason: "invalid-binding"
    });
  });

  it("rejects a clip that violates active MHR parameter limits", () => {
    const invalidClip = { ...clip, keyframes: [frame(0), frame(1000, 2)] };
    expect(resolveMhrActionBinding("WAVE", {
      WAVE: { ...binding, clip: invalidClip }
    }, metadata)).toMatchObject({ available: false, reason: "invalid-clip" });
  });

  it("rejects non-IDLE clips without changing pose or expression channels", () => {
    const staticClip: MhrMotionClip = { ...clip, keyframes: [frame(0), frame(1000)] };
    expect(resolveMhrActionBinding("WAVE", {
      WAVE: { ...binding, clip: staticClip }
    }, metadata)).toMatchObject({ available: false, reason: "no-motion-data" });
  });

  it("resolves an explicit clip binding after runtime metadata validation", () => {
    expect(resolveMhrActionBinding("WAVE", { WAVE: binding }, metadata)).toMatchObject({
      available: true,
      action: "WAVE",
      binding: { clipId: "fixture-wave-001", modelFamily: "MHR test fixture" }
    });
  });
});
