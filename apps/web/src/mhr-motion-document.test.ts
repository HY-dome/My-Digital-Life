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
const validLimits = Array.from({ length: 204 }, () => ({ bounded: true, min: -3, max: 3 }));
const poseParameterNames = Array.from({ length: 204 }, (_, index) => `pose_${index}`);
const faceExpressionNames = Array.from({ length: 72 }, (_, index) => `expression_${index}`);
const validation = { identityMin: -3, identityMax: 3, poseLimits: validLimits, poseParameterNames, faceExpressionNames };

describe("MHR motion JSON document", () => {
  it("exports a versioned, self-describing document with copied coefficient arrays", () => {
    const document = createMhrMotionDocument(clip, family, validation);
    expect(document.schema).toBe("mhr-motion-clip/v1");
    expect(document.model).toEqual({
      family,
      identityCoefficientCount: 45,
      poseParameterCount: 204,
      faceExpressionCount: 72,
      identityCoefficientRange: { min: -3, max: 3 },
      poseParameterNames,
      faceExpressionNames
    });
    expect(document.keyframes).not.toBe(clip.keyframes);
    expect(serializeMhrMotionDocument(clip, family, validation)).toContain('"schema": "mhr-motion-clip/v1"');
  });

  it("round-trips a valid clip against the active model family", () => {
    const json = serializeMhrMotionDocument(clip, family, validation);
    expect(parseMhrMotionDocument(json, family, validation)).toEqual(clip);
  });

  it("rejects unsupported schemas and model mismatches", () => {
    const document = createMhrMotionDocument(clip, family, validation);
    expect(() => parseMhrMotionDocument(JSON.stringify({ ...document, schema: "mhr-motion-clip/v2" }), family, validation)).toThrow(/Unsupported/);
    expect(() => parseMhrMotionDocument(JSON.stringify(document), "Different MHR build", validation)).toThrow(/does not match/);
    expect(() => parseMhrMotionDocument(JSON.stringify({
      ...document,
      model: { ...document.model, poseParameterCount: 203 }
    }), family, validation)).toThrow(/does not match/);
  });

  it("rejects malformed coefficient dimensions and invalid frame timing", () => {
    const document = createMhrMotionDocument(clip, family, validation);
    const malformed = { ...document, keyframes: [{ ...frame(0), identityCoeffs: [0] }, frame(1000)] };
    expect(() => parseMhrMotionDocument(JSON.stringify(malformed), family, validation)).toThrow(/45 finite numbers/);
    const duplicateTimes = { ...document, keyframes: [frame(0), frame(0)] };
    expect(() => parseMhrMotionDocument(JSON.stringify(duplicateTimes), family, validation)).toThrow(/strictly increasing/);
  });

  it("enforces active MHR pose ranges on import", () => {
    const document = createMhrMotionDocument(clip, family, validation);
    const limits = Array.from({ length: 204 }, () => ({ bounded: true, min: -0.25, max: 0.25 }));
    const outside = { ...document, keyframes: [frame(0), { ...frame(1000), modelParameters: Array(204).fill(0.5) }] };
    expect(() => parseMhrMotionDocument(JSON.stringify(outside), family, { identityMin: -3, identityMax: 3, poseLimits: limits, poseParameterNames, faceExpressionNames })).toThrow(/explicit MHR range/);
  });

  it("rejects a clip created for a different pose parameter mapping", () => {
    const document = createMhrMotionDocument(clip, family, validation);
    const otherNames = [...poseParameterNames];
    otherNames[17] = "different_parameter";
    expect(() => parseMhrMotionDocument(JSON.stringify(document), family, {
      ...validation,
      poseParameterNames: otherNames
    })).toThrow(/does not match/);
  });

  it("rejects a clip created for a different facial expression mapping", () => {
    const document = createMhrMotionDocument(clip, family, validation);
    const otherNames = [...faceExpressionNames];
    otherNames[24] = "jawDifferent";
    expect(() => parseMhrMotionDocument(JSON.stringify(document), family, {
      ...validation,
      faceExpressionNames: otherNames
    })).toThrow(/does not match/);
  });

  it("requires complete active runtime limits before import", () => {
    const document = createMhrMotionDocument(clip, family, validation);
    expect(() => parseMhrMotionDocument(JSON.stringify(document), family, undefined as never)).toThrow(/Complete active MHR/);
  });

  it("rejects empty, invalid and oversized JSON input", () => {
    expect(() => parseMhrMotionDocument("", family, validation)).toThrow(/8 MiB/);
    expect(() => parseMhrMotionDocument("{", family, validation)).toThrow(/valid JSON/);
    expect(() => parseMhrMotionDocument(" ".repeat(MHR_MOTION_DOCUMENT_MAX_BYTES + 1), family, validation)).toThrow(/8 MiB/);
  });
});
