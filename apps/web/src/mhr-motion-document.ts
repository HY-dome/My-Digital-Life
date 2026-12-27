import {
  MHR_FACE_EXPRESSION_COUNT,
  MHR_IDENTITY_COEFFICIENT_COUNT,
  MHR_MAX_CLIP_DURATION_MS,
  MHR_MAX_KEYFRAMES,
  MHR_POSE_PARAMETER_COUNT,
  validateMhrMotionClip,
  type MhrMotionClip,
  type MhrMotionValidationOptions,
  type MhrPoseParameterLimit
} from "./mhr-motion-timeline";

export const MHR_MOTION_DOCUMENT_SCHEMA = "mhr-motion-clip/v1";
export const MHR_MOTION_DOCUMENT_MAX_BYTES = 8 * 1024 * 1024;

export type MhrMotionDocumentValidationOptions = MhrMotionValidationOptions & {
  identityMin: number;
  identityMax: number;
  poseLimits: MhrPoseParameterLimit[];
  poseParameterNames: string[];
  faceExpressionNames: string[];
};

export type MhrMotionDocument = {
  schema: typeof MHR_MOTION_DOCUMENT_SCHEMA;
  model: {
    family: string;
    identityCoefficientCount: typeof MHR_IDENTITY_COEFFICIENT_COUNT;
    poseParameterCount: typeof MHR_POSE_PARAMETER_COUNT;
    faceExpressionCount: typeof MHR_FACE_EXPRESSION_COUNT;
    identityCoefficientRange: { min: number; max: number };
    poseParameterNames: string[];
    faceExpressionNames: string[];
  };
  durationMs: number;
  keyframes: MhrMotionClip["keyframes"];
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function createMhrMotionDocument(
  clip: MhrMotionClip,
  modelFamily: string,
  options: MhrMotionDocumentValidationOptions
): MhrMotionDocument {
  if (typeof modelFamily !== "string" || !modelFamily.trim()) throw new Error("MHR model family is required for export");
  if (!Array.isArray(options.poseParameterNames) || options.poseParameterNames.length !== MHR_POSE_PARAMETER_COUNT ||
      !options.poseParameterNames.every((name) => typeof name === "string" && name.trim()) ||
      new Set(options.poseParameterNames).size !== MHR_POSE_PARAMETER_COUNT ||
      !Array.isArray(options.faceExpressionNames) || options.faceExpressionNames.length !== MHR_FACE_EXPRESSION_COUNT ||
      !options.faceExpressionNames.every((name) => typeof name === "string" && name.trim()) ||
      new Set(options.faceExpressionNames).size !== MHR_FACE_EXPRESSION_COUNT) {
    throw new Error("Complete, unique active MHR pose parameter names are required for export");
  }
  validateMhrMotionClip(clip, options);
  return {
    schema: MHR_MOTION_DOCUMENT_SCHEMA,
    model: {
      family: modelFamily,
      identityCoefficientCount: MHR_IDENTITY_COEFFICIENT_COUNT,
      poseParameterCount: MHR_POSE_PARAMETER_COUNT,
      faceExpressionCount: MHR_FACE_EXPRESSION_COUNT,
      identityCoefficientRange: { min: options.identityMin, max: options.identityMax },
      poseParameterNames: [...options.poseParameterNames],
      faceExpressionNames: [...options.faceExpressionNames]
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

export function serializeMhrMotionDocument(
  clip: MhrMotionClip,
  modelFamily: string,
  options: MhrMotionDocumentValidationOptions
): string {
  return JSON.stringify(createMhrMotionDocument(clip, modelFamily, options), null, 2);
}

/** Parse an inert JSON document and validate it against the currently loaded MHR model metadata. */
export function parseMhrMotionDocument(
  source: string,
  expectedModelFamily: string,
  options: MhrMotionDocumentValidationOptions
): MhrMotionClip {
  if (typeof expectedModelFamily !== "string" || !expectedModelFamily.trim()) {
    throw new Error("Active MHR model family is required for import");
  }
  if (!options || !Array.isArray(options.poseLimits) || options.poseLimits.length !== MHR_POSE_PARAMETER_COUNT ||
      !Number.isFinite(options.identityMin) || !Number.isFinite(options.identityMax) ||
      !Array.isArray(options.poseParameterNames) || options.poseParameterNames.length !== MHR_POSE_PARAMETER_COUNT ||
      !options.poseParameterNames.every((name) => typeof name === "string" && name.trim()) ||
      new Set(options.poseParameterNames).size !== MHR_POSE_PARAMETER_COUNT ||
      !Array.isArray(options.faceExpressionNames) || options.faceExpressionNames.length !== MHR_FACE_EXPRESSION_COUNT ||
      !options.faceExpressionNames.every((name) => typeof name === "string" && name.trim()) ||
      new Set(options.faceExpressionNames).size !== MHR_FACE_EXPRESSION_COUNT) {
    throw new Error("Complete active MHR identity and pose metadata is required for import");
  }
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
      parsed.model.faceExpressionCount !== MHR_FACE_EXPRESSION_COUNT ||
      !isRecord(parsed.model.identityCoefficientRange) ||
      parsed.model.identityCoefficientRange.min !== options.identityMin ||
      parsed.model.identityCoefficientRange.max !== options.identityMax ||
      !Array.isArray(parsed.model.poseParameterNames) ||
      parsed.model.poseParameterNames.length !== MHR_POSE_PARAMETER_COUNT ||
      !parsed.model.poseParameterNames.every((name, index) => name === options.poseParameterNames[index]) ||
      !Array.isArray(parsed.model.faceExpressionNames) ||
      parsed.model.faceExpressionNames.length !== MHR_FACE_EXPRESSION_COUNT ||
      !parsed.model.faceExpressionNames.every((name, index) => name === options.faceExpressionNames[index])) {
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
