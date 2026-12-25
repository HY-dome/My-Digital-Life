import { describe, expect, it } from "vitest";
import {
  MHR_MOTION_DOCUMENT_MAX_BYTES,
  createMhrMotionDocument,
  parseMhrMotionDocument,
  serializeMhrMotionDocument
} from "./mhr-motion-document";
import type { MhrMotionClip } from "./mhr-motion-timeline";

const frame = (timeMs: number, identity = 0) => ({
  timeMs,
  identityCoeffs: Array(45).fill(identity),
  modelParameters: Array(204).fill(0),
  faceExpressionCoeffs: Array(72).fill(0)
});
const clip: MhrMotionClip = { version: 1, durationMs: 1000, keyframes: [frame(0), frame(1000, 1)] };
const family = "MHR v1.2.2";

describe("MHR motion JSON document", () => {
  it("exports a versioned, self-describing document with copied coefficient arrays", () => {
    const document = createMhrMotionDocument(clip, family);
    expect(document.schema).toBe("mhr-motion-clip/v1");
    expect(document.model).toEqual({
      family,
      identityCoefficientCount: 45,
      poseParameterCount: 204,
      faceExpressionCount: 72
    });
    expect(document.keyframes).not.toBe(clip.keyframes);
    expect(serializeMhrMotionDocument(clip, family)).toContain('"schema": "mhr-motion-clip/v1"');
  });

  it("round-trips a valid clip against the active model family", () => {
    const json = serializeMhrMotionDocument(clip, family);
    expect(parseMhrMotionDocument(json, family)).toEqual(clip);
  });

  it("rejects unsupported schemas and model mismatches", () => {
    const document = createMhrMotionDocument(clip, family);
    expect(() => parseMhrMotionDocument(JSON.stringify({ ...document, schema: "mhr-motion-clip/v2" }), family)).toThrow(/Unsupported/);
    expect(() => parseMhrMotionDocument(JSON.stringify(document), "Different MHR build")).toThrow(/does not match/);
    expect(() => parseMhrMotionDocument(JSON.stringify({
      ...document,
      model: { ...document.model, poseParameterCount: 203 }
    }), family)).toThrow(/does not match/);
  });

  it("rejects malformed coefficient dimensions and invalid frame timing", () => {
    const document = createMhrMotionDocument(clip, family);
    const malformed = { ...document, keyframes: [{ ...frame(0), identityCoeffs: [0] }, frame(1000)] };
    expect(() => parseMhrMotionDocument(JSON.stringify(malformed), family)).toThrow(/45 finite numbers/);
    const duplicateTimes = { ...document, keyframes: [frame(0), frame(0)] };
    expect(() => parseMhrMotionDocument(JSON.stringify(duplicateTimes), family)).toThrow(/strictly increasing/);
  });

  it("enforces active MHR pose ranges on import", () => {
    const document = createMhrMotionDocument(clip, family);
    const limits = Array.from({ length: 204 }, () => ({ bounded: true, min: -0.25, max: 0.25 }));
    const outside = { ...document, keyframes: [frame(0), { ...frame(1000), modelParameters: Array(204).fill(0.5) }] };
    expect(() => parseMhrMotionDocument(JSON.stringify(outside), family, { poseLimits: limits })).toThrow(/explicit MHR range/);
  });

  it("rejects empty, invalid and oversized JSON input", () => {
    expect(() => parseMhrMotionDocument("", family)).toThrow(/8 MiB/);
    expect(() => parseMhrMotionDocument("{", family)).toThrow(/valid JSON/);
    expect(() => parseMhrMotionDocument(" ".repeat(MHR_MOTION_DOCUMENT_MAX_BYTES + 1), family)).toThrow(/8 MiB/);
  });
});
