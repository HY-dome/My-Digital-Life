import {
  MHR_FACE_EXPRESSION_COUNT,
  MHR_IDENTITY_COEFFICIENT_COUNT,
  MHR_MAX_CLIP_DURATION_MS,
  MHR_MAX_KEYFRAMES,
  MHR_POSE_PARAMETER_COUNT,
  validateMhrMotionClip,
  type MhrMotionClip,
  type MhrMotionValidationOptions
} from "./mhr-motion-timeline";

export const MHR_MOTION_DOCUMENT_SCHEMA = "mhr-motion-clip/v1";
export const MHR_MOTION_DOCUMENT_MAX_BYTES = 8 * 1024 * 1024;

export type MhrMotionDocument = {
  schema: typeof MHR_MOTION_DOCUMENT_SCHEMA;
  model: {
    family: string;
    identityCoefficientCount: typeof MHR_IDENTITY_COEFFICIENT_COUNT;
    poseParameterCount: typeof MHR_POSE_PARAMETER_COUNT;
    faceExpressionCount: typeof MHR_FACE_EXPRESSION_COUNT;
  };
  durationMs: number;
  keyframes: MhrMotionClip["keyframes"];
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function createMhrMotionDocument(clip: MhrMotionClip, modelFamily: string): MhrMotionDocument {
  if (!modelFamily.trim()) throw new Error("MHR model family is required for export");
  validateMhrMotionClip(clip);
  return {
    schema: MHR_MOTION_DOCUMENT_SCHEMA,
    model: {
      family: modelFamily,
      identityCoefficientCount: MHR_IDENTITY_COEFFICIENT_COUNT,
      poseParameterCount: MHR_POSE_PARAMETER_COUNT,
      faceExpressionCount: MHR_FACE_EXPRESSION_COUNT
    },
    durationMs: clip.durationMs,
    keyframes: clip.keyframes.map((frame) => ({
      timeMs: frame.timeMs,
      identityCoeffs: [...frame.identityCoeffs],
      modelParameters: [...frame.modelParameters],
      faceExpressionCoeffs: [...frame.faceExpressionCoeffs]
    }))
  };
}

export function serializeMhrMotionDocument(clip: MhrMotionClip, modelFamily: string): string {
  return JSON.stringify(createMhrMotionDocument(clip, modelFamily), null, 2);
}

/** Parse an inert JSON document and validate it against the currently loaded MHR model metadata. */
export function parseMhrMotionDocument(
  source: string,
  expectedModelFamily: string,
  options: MhrMotionValidationOptions = {}
): MhrMotionClip {
  if (typeof source !== "string" || source.length === 0 ||
      new TextEncoder().encode(source).byteLength > MHR_MOTION_DOCUMENT_MAX_BYTES) {
    throw new Error("MHR motion JSON must be non-empty and no larger than 8 MiB");
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(source) as unknown;
  } catch {
    throw new Error("MHR motion file is not valid JSON");
  }
  if (!isRecord(parsed) || parsed.schema !== MHR_MOTION_DOCUMENT_SCHEMA ||
      !isRecord(parsed.model) || !Array.isArray(parsed.keyframes)) {
    throw new Error("Unsupported or malformed MHR motion document");
  }
  if (parsed.model.family !== expectedModelFamily ||
      parsed.model.identityCoefficientCount !== MHR_IDENTITY_COEFFICIENT_COUNT ||
      parsed.model.poseParameterCount !== MHR_POSE_PARAMETER_COUNT ||
      parsed.model.faceExpressionCount !== MHR_FACE_EXPRESSION_COUNT) {
    throw new Error("MHR motion document model metadata does not match the active runtime");
  }
  const clip: MhrMotionClip = {
    version: 1,
    durationMs: parsed.durationMs as number,
    keyframes: parsed.keyframes as MhrMotionClip["keyframes"]
  };
  return validateMhrMotionClip(clip, {
    maxDurationMs: MHR_MAX_CLIP_DURATION_MS,
    maxKeyframes: MHR_MAX_KEYFRAMES,
    ...options
  });
}
