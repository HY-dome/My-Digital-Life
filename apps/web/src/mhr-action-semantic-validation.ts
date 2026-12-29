import type { MhrClipAction } from "./mhr-action-contract";
import { validateMhrGlobalSkeleton, type MhrGlobalSkeleton } from "./mhr-skeleton-transforms";
import type { MhrSkeletonMotionSample } from "./mhr-skeleton-motion-analysis";

export type MhrSemanticAxis = "x" | "y" | "z";
export type MhrActionSemanticFeature =
  | { id: string; kind: "joint_axis_excursion_m"; joint: string; axis: MhrSemanticAxis; expectedMin: number; expectedMax: number }
  | { id: string; kind: "relative_joint_axis_excursion_m"; joint: string; referenceJoint: string; axis: MhrSemanticAxis; expectedMin: number; expectedMax: number }
  | { id: string; kind: "relative_joint_axis_path_length_m"; joint: string; referenceJoint: string; axis: MhrSemanticAxis; expectedMin: number; expectedMax: number }
  | { id: string; kind: "relative_joint_axis_mean_m"; joint: string; referenceJoint: string; axis: MhrSemanticAxis; expectedMin: number; expectedMax: number }
  | { id: string; kind: "joint_pair_distance_mean_m"; jointA: string; jointB: string; expectedMin: number; expectedMax: number };
export type MhrActionSemanticProfile = {
  version: 1; action: MhrClipAction; modelFamily: string; rigTopologyFingerprint: string;
  calibration: { referenceClipId: string; reviewer: string; reviewedAt: string; notes: string };
  features: MhrActionSemanticFeature[];
};
export type MhrActionSemanticFeatureResult = {
  id: string; kind: MhrActionSemanticFeature["kind"]; observed: number;
  expectedMin: number; expectedMax: number; unit: "meters"; passed: boolean;
};
export type MhrActionSemanticValidation = {
  status: "not_configured" | "insufficient_samples" | "rig_mismatch" |
    "within_calibrated_envelope" | "outside_calibrated_envelope";
  rigTopologyFingerprint: string | null;
  featureResults: MhrActionSemanticFeatureResult[];
  interpretation: "reference_envelope_conformance_only_not_semantic_truth_or_biomechanical_validation";
  detail: string;
};
const INTERPRETATION = "reference_envelope_conformance_only_not_semantic_truth_or_biomechanical_validation" as const;
function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
export function fingerprintMhrRigTopology(skeleton: MhrGlobalSkeleton): string {
  const canonical = skeleton.joints.map((joint) => joint.index + ":" + joint.name + ":" + joint.parent_index).join("|");
  let hash = 0x811c9dc5;
  for (let i = 0; i < canonical.length; i += 1) { hash ^= canonical.charCodeAt(i); hash = Math.imul(hash, 0x01000193); }
  return (hash >>> 0).toString(16).padStart(8, "0");
}
export function validateMhrActionSemanticProfile(value: unknown, action: MhrClipAction, modelFamily: string): MhrActionSemanticProfile {
  if (!isRecord(value) || value.version !== 1 || value.action !== action || value.modelFamily !== modelFamily ||
      typeof value.rigTopologyFingerprint !== "string" || !/^[0-9a-f]{8}$/.test(value.rigTopologyFingerprint) ||
      !isRecord(value.calibration) || typeof value.calibration.referenceClipId !== "string" || !value.calibration.referenceClipId.trim() ||
      typeof value.calibration.reviewer !== "string" || !value.calibration.reviewer.trim() ||
      typeof value.calibration.reviewedAt !== "string" || !Number.isFinite(Date.parse(value.calibration.reviewedAt)) ||
      typeof value.calibration.notes !== "string" || !value.calibration.notes.trim() ||
      !Array.isArray(value.features) || value.features.length < 1 || value.features.length > 32) {
    throw new Error("MHR action semantic profile metadata is incomplete or inconsistent");
  }
  const ids = new Set<string>();
  for (const raw of value.features) {
    if (!isRecord(raw) || typeof raw.id !== "string" || !raw.id.trim() || ids.has(raw.id) ||
        typeof raw.expectedMin !== "number" || !Number.isFinite(raw.expectedMin) ||
        typeof raw.expectedMax !== "number" || !Number.isFinite(raw.expectedMax) || raw.expectedMin > raw.expectedMax) {
      throw new Error("MHR action semantic profile contains an invalid feature range or ID");
    }
    ids.add(raw.id);
    if (raw.kind === "joint_axis_excursion_m") {
      if (typeof raw.joint !== "string" || !raw.joint.trim() || !["x", "y", "z"].includes(String(raw.axis))) {
        throw new Error("MHR semantic joint-axis excursion feature is malformed");
      }
    } else if (raw.kind === "relative_joint_axis_excursion_m") {
      if (typeof raw.joint !== "string" || !raw.joint.trim() || typeof raw.referenceJoint !== "string" ||
          !raw.referenceJoint.trim() || raw.joint === raw.referenceJoint || !["x", "y", "z"].includes(String(raw.axis))) {
        throw new Error("MHR semantic relative-joint excursion feature is malformed");
      }
    } else if (raw.kind === "relative_joint_axis_path_length_m") {
      if (typeof raw.joint !== "string" || !raw.joint.trim() || typeof raw.referenceJoint !== "string" ||
          !raw.referenceJoint.trim() || raw.joint === raw.referenceJoint || !["x", "y", "z"].includes(String(raw.axis))) {
        throw new Error("MHR semantic relative-joint path-length feature is malformed");
      }
    } else if (raw.kind === "relative_joint_axis_mean_m") {
      if (typeof raw.joint !== "string" || !raw.joint.trim() || typeof raw.referenceJoint !== "string" ||
          !raw.referenceJoint.trim() || raw.joint === raw.referenceJoint || !["x", "y", "z"].includes(String(raw.axis))) {
        throw new Error("MHR semantic relative-joint feature is malformed");
      }
    } else if (raw.kind === "joint_pair_distance_mean_m") {
      if (typeof raw.jointA !== "string" || !raw.jointA.trim() || typeof raw.jointB !== "string" ||
          !raw.jointB.trim() || raw.jointA === raw.jointB) {
        throw new Error("MHR semantic joint-pair feature is malformed");
      }
    } else throw new Error("MHR action semantic profile contains an unsupported feature kind");
  }
  return value as unknown as MhrActionSemanticProfile;
}
function notConfigured(detail: string): MhrActionSemanticValidation {
  return { status: "not_configured", rigTopologyFingerprint: null, featureResults: [], interpretation: INTERPRETATION, detail };
}
function findJoint(skeleton: MhrGlobalSkeleton, name: string) {
  const joint = skeleton.joints.find((item) => item.name === name);
  if (!joint) throw new Error("Calibrated semantic profile references unknown rig joint: " + name);
  return joint;
}
export function analyzeMhrActionSemanticProfile(
  profile: MhrActionSemanticProfile | null | undefined, action: MhrClipAction,
  modelFamily: string, samples: MhrSkeletonMotionSample[]
): MhrActionSemanticValidation {
  if (!profile) return notConfigured("No calibrated semantic profile is registered for " + action + ".");
  const validated = validateMhrActionSemanticProfile(profile, action, modelFamily);
  if (!Array.isArray(samples) || samples.length < 2) {
    return { status: "insufficient_samples", rigTopologyFingerprint: null, featureResults: [],
      interpretation: INTERPRETATION, detail: "At least two successful real MHR runtime skeleton observations are required." };
  }
  let previousTime = -Infinity, actualFingerprint = "";
  for (const sample of samples) {
    if (!sample || !Number.isFinite(sample.timeMs) || sample.timeMs <= previousTime) {
      throw new Error("Semantic validation requires strictly increasing playback sample times");
    }
    previousTime = sample.timeMs;
    validateMhrGlobalSkeleton(sample.skeleton);
    if (sample.skeleton.joint_count !== 127) throw new Error("Semantic validation requires the 127-joint runtime rig");
    const fingerprint = fingerprintMhrRigTopology(sample.skeleton);
    if (actualFingerprint && actualFingerprint !== fingerprint) {
      return {
        status: "rig_mismatch", rigTopologyFingerprint: fingerprint, featureResults: [],
        interpretation: INTERPRETATION,
        detail: "The runtime rig topology changed between observed action samples."
      };
    }
    actualFingerprint = fingerprint;
  }
  if (actualFingerprint !== validated.rigTopologyFingerprint) {
    return { status: "rig_mismatch", rigTopologyFingerprint: actualFingerprint, featureResults: [],
      interpretation: INTERPRETATION, detail: "The calibrated profile fingerprint does not match the observed runtime rig topology." };
  }
  const axisIndex = { x: 0, y: 1, z: 2 } as const;
  const featureResults = validated.features.map((feature) => {
    let observed: number;
    if (feature.kind === "joint_axis_excursion_m") {
      const values = samples.map((sample) => findJoint(sample.skeleton, feature.joint).global_position_m[axisIndex[feature.axis]]);
      observed = Math.max(...values) - Math.min(...values);
    } else if (feature.kind === "relative_joint_axis_excursion_m") {
      const values = samples.map((sample) =>
        findJoint(sample.skeleton, feature.joint).global_position_m[axisIndex[feature.axis]] -
        findJoint(sample.skeleton, feature.referenceJoint).global_position_m[axisIndex[feature.axis]]);
      observed = Math.max(...values) - Math.min(...values);
    } else if (feature.kind === "relative_joint_axis_path_length_m") {
      const values = samples.map((sample) =>
        findJoint(sample.skeleton, feature.joint).global_position_m[axisIndex[feature.axis]] -
        findJoint(sample.skeleton, feature.referenceJoint).global_position_m[axisIndex[feature.axis]]);
      observed = values.slice(1).reduce((sum, value, index) => sum + Math.abs(value - values[index]), 0);
    } else if (feature.kind === "relative_joint_axis_mean_m") {
      const values = samples.map((sample) =>
        findJoint(sample.skeleton, feature.joint).global_position_m[axisIndex[feature.axis]] -
        findJoint(sample.skeleton, feature.referenceJoint).global_position_m[axisIndex[feature.axis]]);
      observed = values.reduce((sum, value) => sum + value, 0) / values.length;
    } else {
      const values = samples.map((sample) => {
        const a = findJoint(sample.skeleton, feature.jointA).global_position_m;
        const b = findJoint(sample.skeleton, feature.jointB).global_position_m;
        return Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
      });
      observed = values.reduce((sum, value) => sum + value, 0) / values.length;
    }
    return { id: feature.id, kind: feature.kind, observed, expectedMin: feature.expectedMin,
      expectedMax: feature.expectedMax, unit: "meters" as const,
      passed: observed >= feature.expectedMin && observed <= feature.expectedMax };
  });
  const passed = featureResults.every((feature) => feature.passed);
  return {
    status: passed ? "within_calibrated_envelope" : "outside_calibrated_envelope",
    rigTopologyFingerprint: actualFingerprint, featureResults, interpretation: INTERPRETATION,
    detail: passed
      ? "Observed runtime measurements are within the supplied human-calibrated reference envelope; this is not proof of semantic correctness or naturalness."
      : "One or more observed runtime measurements are outside the supplied human-calibrated reference envelope."
  };
}
export function createMhrActionSemanticNotConfigured(action: MhrClipAction): MhrActionSemanticValidation {
  return notConfigured("No calibrated semantic profile is registered for " + action + ".");
}
