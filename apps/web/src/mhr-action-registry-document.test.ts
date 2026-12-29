import { describe, expect, it } from "vitest";
import type { MhrActionBinding, MhrActionRuntimeMetadata } from "./mhr-action-contract";
import type { MhrMotionClip } from "./mhr-motion-timeline";
import {
  MHR_ACTION_REGISTRY_FORMAT,
  parseMhrActionRegistry,
  serializeMhrActionRegistry
} from "./mhr-action-registry-document";

const metadata: MhrActionRuntimeMetadata = {
  modelFamily: "MHR registry fixture",
  identityMin: -3,
  identityMax: 3,
  poseLimits: Array.from({ length: 204 }, () => ({ bounded: true, min: -1, max: 1 }))
};
const frame = (timeMs: number, pose: number) => ({
  timeMs,
  identityCoeffs: Array(45).fill(0),
  modelParameters: Array(204).fill(pose),
  faceExpressionCoeffs: Array(72).fill(0)
});
const clip: MhrMotionClip = {
  version: 1,
  durationMs: 1000,
  keyframes: [frame(0, 0), frame(1000, 0.2)]
};
const binding: MhrActionBinding = {
  action: "WAVE",
  clipId: "registry-wave-001",
  modelFamily: metadata.modelFamily,
  source: "runtime-capture",
  loop: "once",
  returnToIdle: false,
  semanticReview: {
    status: "human-reviewed",
    reviewer: "fixture-reviewer",
    reviewedAt: "2026-12-25T00:00:00.000Z",
    notes: "Synthetic registry fixture for schema tests only."
  },
  clip
};

describe("MHR action registry document", () => {
  it("round-trips reviewed bindings in a versioned model-scoped document", () => {
    const source = serializeMhrActionRegistry({ WAVE: binding }, metadata);
    expect(JSON.parse(source)).toMatchObject({
      format: MHR_ACTION_REGISTRY_FORMAT,
      version: 1,
      modelFamily: metadata.modelFamily
    });
    expect(parseMhrActionRegistry(source, metadata)).toEqual({ WAVE: binding });
  });

  it("rejects registries for a different model family", () => {
    const source = serializeMhrActionRegistry({ WAVE: binding }, metadata);
    expect(() => parseMhrActionRegistry(source, {
      ...metadata, modelFamily: "different MHR model"
    })).toThrow(/different model family/);
  });

  it("rejects unsupported versions, unknown actions, and invalid bindings", () => {
    const source = serializeMhrActionRegistry({ WAVE: binding }, metadata);
    expect(() => parseMhrActionRegistry(source.replace('"version": 1', '"version": 2'), metadata))
      .toThrow(/format or version/);
    const unknown = JSON.parse(source);
    unknown.bindings.DANCE = binding;
    expect(() => parseMhrActionRegistry(JSON.stringify(unknown), metadata)).toThrow(/Unsupported MHR action/);
    const malformed = JSON.parse(source);
    malformed.bindings.WAVE.clipId = "";
    expect(() => parseMhrActionRegistry(JSON.stringify(malformed), metadata)).toThrow(/Invalid WAVE action binding/);
  });

  it("round-trips an optional calibrated semantic profile with the action binding", () => {
    const first = {
      space: "global" as const, coordinate_units: "meters" as const, quaternion_order: "xyzw" as const,
      scale_semantics: "uniform_multiplicative" as const, joint_count: 127,
      joints: Array.from({ length: 127 }, (_, index) => ({ index, name: "joint_" + index, parent_index: index === 0 ? -1 : 0,
        global_position_m: [0, 0, 0] as [number, number, number], global_rotation_xyzw: [0, 0, 0, 1] as [number, number, number, number], global_scale: 1 }))
    };
    const canonical = first.joints.map((joint) => joint.index + ":" + joint.name + ":" + joint.parent_index).join("|");
    let hash = 0x811c9dc5;
    for (let i = 0; i < canonical.length; i += 1) { hash ^= canonical.charCodeAt(i); hash = Math.imul(hash, 0x01000193); }
    const fingerprint = (hash >>> 0).toString(16).padStart(8, "0");
    const semanticProfile = { version: 1 as const, action: "WAVE" as const, modelFamily: metadata.modelFamily,
      rigTopologyFingerprint: fingerprint, calibration: { referenceClipId: "ref-wave", reviewer: "reviewer",
        reviewedAt: "2026-12-29T00:00:00.000Z", notes: "Human-calibrated test envelope." },
      features: [{ id: "hand-excursion", kind: "joint_axis_excursion_m" as const, joint: "joint_5", axis: "x" as const, expectedMin: 0, expectedMax: 1 }] };
    const profiledBinding = { ...binding, semanticProfile };
    const source = serializeMhrActionRegistry({ WAVE: profiledBinding }, metadata);
    expect(parseMhrActionRegistry(source, metadata)).toEqual({ WAVE: profiledBinding });
  });
  it("rejects empty, malformed, and oversized documents", () => {
    expect(() => serializeMhrActionRegistry({}, metadata)).toThrow(/at least one binding/);
    expect(() => parseMhrActionRegistry("{", metadata)).toThrow(/valid JSON/);
    expect(() => parseMhrActionRegistry(" ".repeat(8 * 1024 * 1024 + 1), metadata))
      .toThrow(/8 MiB import limit/);
  });
});
