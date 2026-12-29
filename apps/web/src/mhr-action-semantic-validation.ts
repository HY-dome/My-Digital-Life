import type { MhrClipAction } from "./mhr-action-contract";
import { mhrGlobalSkeletonToLocal, validateMhrGlobalSkeleton, type MhrGlobalSkeleton } from "./mhr-skeleton-transforms";
import type { MhrSkeletonMotionSample } from "./mhr-skeleton-motion-analysis";

export type MhrSemanticAxis = "x" | "y" | "z";
export type MhrActionSemanticFeature =
  | { id: string; kind: "joint_axis_excursion_m"; joint: string; axis: MhrSemanticAxis; expectedMin: number; expectedMax: number }
  | { id: string; kind: "relative_joint_axis_excursion_m"; joint: string; referenceJoint: string; axis: MhrSemanticAxis; expectedMin: number; expectedMax: number }
  | { id: string; kind: "relative_joint_axis_path_length_m"; joint: string; referenceJoint: string; axis: MhrSemanticAxis; expectedMin: number; expectedMax: number }
  | { id: string; kind: "relative_joint_path_length_3d_m"; joint: string; referenceJoint: string; expectedMin: number; expectedMax: number }
  | { id: string; kind: "relative_joint_rotation_excursion_rad"; joint: string; referenceJoint: string; expectedMin: number; expectedMax: number }
  | { id: string; kind: "relative_joint_rotation_path_length_rad"; joint: string; referenceJoint: string; expectedMin: number; expectedMax: number }
  | { id: string; kind: "parent_child_local_translation_excursion_m"; joint: string; parentJoint: string; expectedMin: number; expectedMax: number }
  | { id: string; kind: "parent_child_local_rotation_excursion_rad"; joint: string; parentJoint: string; expectedMin: number; expectedMax: number }
  | { id: string; kind: "relative_joint_axis_mean_m"; joint: string; referenceJoint: string; axis: MhrSemanticAxis; expectedMin: number; expectedMax: number }
  | { id: string; kind: "joint_pair_distance_mean_m"; jointA: string; jointB: string; expectedMin: number; expectedMax: number };
export type MhrActionSemanticProfile = {
  version: 1; action: MhrClipAction; modelFamily: string; rigTopologyFingerprint: string;
  calibration: { referenceClipId: string; reviewer: string; reviewedAt: string; notes: string };
  features: MhrActionSemanticFeature[];
};
export type MhrActionSemanticFeatureResult = {
  id: string; kind: MhrActionSemanticFeature["kind"]; observed: number;
  expectedMin: number; expectedMax: number; unit: "meters" | "radians"; passed: boolean;
};
export type MhrActionSemanticValidation = {
  status: "not_configured" | "insufficient_samples" | "inconclusive_decimated_samples" | "rig_mismatch" |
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
    } else if (raw.kind === "relative_joint_path_length_3d_m") {
      if (typeof raw.joint !== "string" || !raw.joint.trim() || typeof raw.referenceJoint !== "string" ||
          !raw.referenceJoint.trim() || raw.joint === raw.referenceJoint) {
        throw new Error("MHR semantic relative-joint 3D path-length feature is malformed");
      }
    } else if (raw.kind === "relative_joint_rotation_excursion_rad") {
      if (typeof raw.joint !== "string" || !raw.joint.trim() || typeof raw.referenceJoint !== "string" ||
          !raw.referenceJoint.trim() || raw.joint === raw.referenceJoint || raw.expectedMin < 0 || raw.expectedMax > Math.PI) {
        throw new Error("MHR semantic relative-joint rotation feature is malformed");
      }
    } else if (raw.kind === "relative_joint_rotation_path_length_rad") {
      if (typeof raw.joint !== "string" || !raw.joint.trim() || typeof raw.referenceJoint !== "string" ||
          !raw.referenceJoint.trim() || raw.joint === raw.referenceJoint || raw.expectedMin < 0) {
        throw new Error("MHR semantic relative-joint rotation path-length feature is malformed");
      }
    } else if (raw.kind === "parent_child_local_translation_excursion_m") {
      if (typeof raw.joint !== "string" || !raw.joint.trim() || typeof raw.parentJoint !== "string" ||
          !raw.parentJoint.trim() || raw.joint === raw.parentJoint || raw.expectedMin < 0) {
        throw new Error("MHR semantic parent-child local translation feature is malformed");
      }
    } else if (raw.kind === "parent_child_local_rotation_excursion_rad") {
      if (typeof raw.joint !== "string" || !raw.joint.trim() || typeof raw.parentJoint !== "string" ||
          !raw.parentJoint.trim() || raw.joint === raw.parentJoint || raw.expectedMin < 0 || raw.expectedMax > Math.PI) {
        throw new Error("MHR semantic parent-child local rotation feature is malformed");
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
function finiteMeasurement(value: number, label: string): number {
  if (!Number.isFinite(value)) throw new Error("MHR semantic measurement is non-finite: " + label);
  return value;
}
function timeWeightedMean(values: number[], timesMs: number[]): number {
  if (values.length < 2 || values.length !== timesMs.length) {
    throw new Error("MHR semantic time-weighted mean requires matching sample values and timestamps");
  }
  const duration = timesMs[timesMs.length - 1] - timesMs[0];
  if (!Number.isFinite(duration) || duration <= 0) {
    throw new Error("MHR semantic time-weighted mean requires a finite positive duration");
  }
  let mean = 0;
  for (let index = 0; index < values.length - 1; index += 1) {
    const interval = timesMs[index + 1] - timesMs[index];
    const fraction = interval / duration;
    const intervalMean = values[index] / 2 + values[index + 1] / 2;
    mean = finiteMeasurement(mean + intervalMean * fraction, "time-weighted mean");
  }
  return mean;
}
function multiplyQuaternion(a: number[], b: number[]): number[] {
  return [
    a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1],
    a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0],
    a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3],
    a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2]
  ];
}
function normalizeQuaternion(values: number[]): number[] {
  const norm = Math.hypot(...values);
  if (!Number.isFinite(norm) || norm <= 1e-8) {
    throw new Error("MHR semantic rotation measurement requires a finite non-zero quaternion");
  }
  return values.map((value) => value / norm);
}
function relativeJointOrientation(joint: number[], reference: number[]): number[] {
  const normalizedJoint = normalizeQuaternion(joint);
  const normalizedReference = normalizeQuaternion(reference);
  const inverseReference = [-normalizedReference[0], -normalizedReference[1], -normalizedReference[2], normalizedReference[3]];
  return multiplyQuaternion(inverseReference, normalizedJoint);
}
function quaternionAngularDistance(a: number[], b: number[]): number {
  const dot = Math.abs(a.reduce((sum, value, index) => sum + value * b[index], 0));
  return 2 * Math.acos(Math.max(0, Math.min(1, dot)));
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
  modelFamily: string, samples: MhrSkeletonMotionSample[],
  options: { samplesDecimated?: boolean } = {}
): MhrActionSemanticValidation {
  if (!profile) return notConfigured("No calibrated semantic profile is registered for " + action + ".");
  const validated = validateMhrActionSemanticProfile(profile, action, modelFamily);
  if (!Array.isArray(samples) || samples.length < 2) {
    return { status: "insufficient_samples", rigTopologyFingerprint: null, featureResults: [],
      interpretation: INTERPRETATION, detail: "At least two successful real MHR runtime skeleton observations are required." };
  }
  if (samples.length > 4096) {
    throw new Error("MHR semantic validation requires no more than 4096 observed samples");
  }
  if (options.samplesDecimated === true) {
    return {
      status: "inconclusive_decimated_samples", rigTopologyFingerprint: null, featureResults: [],
      interpretation: INTERPRETATION,
      detail: "Playback observations were decimated to limit memory. Unobserved intermediate motion can change path, excursion, and mean measurements; no calibrated-envelope result is issued."
    };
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
  for (const feature of validated.features) {
    if (feature.kind !== "parent_child_local_translation_excursion_m" &&
        feature.kind !== "parent_child_local_rotation_excursion_rad") continue;
    for (const sample of samples) {
      const child = findJoint(sample.skeleton, feature.joint);
      const parent = findJoint(sample.skeleton, feature.parentJoint);
      if (child.parent_index !== parent.index) {
        return {
          status: "rig_mismatch", rigTopologyFingerprint: actualFingerprint, featureResults: [],
          interpretation: INTERPRETATION,
          detail: "The configured parent joint is not the direct runtime parent of " + feature.joint + "."
        };
      }
    }
  }
  const axisIndex = { x: 0, y: 1, z: 2 } as const;
  const featureResults = validated.features.map((feature) => {
    let observed: number;
    if (feature.kind === "joint_axis_excursion_m") {
      const values = samples.map((sample) => finiteMeasurement(
        findJoint(sample.skeleton, feature.joint).global_position_m[axisIndex[feature.axis]], feature.id
      ));
      const minimum = values.reduce((selected, value) => Math.min(selected, value), Infinity);
      const maximum = values.reduce((selected, value) => Math.max(selected, value), -Infinity);
      observed = finiteMeasurement(maximum - minimum, feature.id);
    } else if (feature.kind === "relative_joint_axis_excursion_m") {
      const values = samples.map((sample) => finiteMeasurement(
        findJoint(sample.skeleton, feature.joint).global_position_m[axisIndex[feature.axis]] -
        findJoint(sample.skeleton, feature.referenceJoint).global_position_m[axisIndex[feature.axis]], feature.id
      ));
      const minimum = values.reduce((selected, value) => Math.min(selected, value), Infinity);
      const maximum = values.reduce((selected, value) => Math.max(selected, value), -Infinity);
      observed = finiteMeasurement(maximum - minimum, feature.id);
    } else if (feature.kind === "relative_joint_axis_path_length_m") {
      const values = samples.map((sample) => finiteMeasurement(
        findJoint(sample.skeleton, feature.joint).global_position_m[axisIndex[feature.axis]] -
        findJoint(sample.skeleton, feature.referenceJoint).global_position_m[axisIndex[feature.axis]], feature.id
      ));
      observed = values.slice(1).reduce((sum, value, index) =>
        finiteMeasurement(sum + Math.abs(value - values[index]), feature.id), 0);
    } else if (feature.kind === "relative_joint_path_length_3d_m") {
      const values = samples.map((sample) => {
        const joint = findJoint(sample.skeleton, feature.joint).global_position_m;
        const reference = findJoint(sample.skeleton, feature.referenceJoint).global_position_m;
        return [
          finiteMeasurement(joint[0] - reference[0], feature.id),
          finiteMeasurement(joint[1] - reference[1], feature.id),
          finiteMeasurement(joint[2] - reference[2], feature.id)
        ] as const;
      });
      observed = values.slice(1).reduce((sum, value, index) => {
        const previous = values[index];
        const distance = Math.hypot(value[0] - previous[0], value[1] - previous[1], value[2] - previous[2]);
        return finiteMeasurement(sum + finiteMeasurement(distance, feature.id), feature.id);
      }, 0);
    } else if (feature.kind === "relative_joint_rotation_excursion_rad") {
      const initial = relativeJointOrientation(
        findJoint(samples[0].skeleton, feature.joint).global_rotation_xyzw,
        findJoint(samples[0].skeleton, feature.referenceJoint).global_rotation_xyzw
      );
      observed = samples.reduce((maximum, sample) => {
        const relative = relativeJointOrientation(
          findJoint(sample.skeleton, feature.joint).global_rotation_xyzw,
          findJoint(sample.skeleton, feature.referenceJoint).global_rotation_xyzw
        );
        return Math.max(maximum, finiteMeasurement(quaternionAngularDistance(initial, relative), feature.id));
      }, 0);
    } else if (feature.kind === "relative_joint_rotation_path_length_rad") {
      const orientations = samples.map((sample) => relativeJointOrientation(
        findJoint(sample.skeleton, feature.joint).global_rotation_xyzw,
        findJoint(sample.skeleton, feature.referenceJoint).global_rotation_xyzw
      ));
      observed = orientations.slice(1).reduce((sum, orientation, index) =>
        finiteMeasurement(sum + finiteMeasurement(quaternionAngularDistance(orientations[index], orientation), feature.id), feature.id), 0);
    } else if (feature.kind === "parent_child_local_translation_excursion_m") {
      const values = samples.map((sample) => {
        const localJoints = mhrGlobalSkeletonToLocal(sample.skeleton);
        const child = findJoint(sample.skeleton, feature.joint);
        const local = localJoints[child.index].local_position_m;
        return finiteMeasurement(Math.hypot(local[0], local[1], local[2]), feature.id);
      });
      const minimum = values.reduce((selected, value) => Math.min(selected, value), Infinity);
      const maximum = values.reduce((selected, value) => Math.max(selected, value), -Infinity);
      observed = finiteMeasurement(maximum - minimum, feature.id);
    } else if (feature.kind === "parent_child_local_rotation_excursion_rad") {
      const localOrientations = samples.map((sample) => {
        const localJoints = mhrGlobalSkeletonToLocal(sample.skeleton);
        const child = findJoint(sample.skeleton, feature.joint);
        return localJoints[child.index].local_rotation_xyzw;
      });
      const initial = localOrientations[0];
      observed = localOrientations.reduce((maximum, orientation) =>
        Math.max(maximum, finiteMeasurement(quaternionAngularDistance(initial, orientation), feature.id)), 0);
    } else if (feature.kind === "relative_joint_axis_mean_m") {
      const values = samples.map((sample) => finiteMeasurement(
        findJoint(sample.skeleton, feature.joint).global_position_m[axisIndex[feature.axis]] -
        findJoint(sample.skeleton, feature.referenceJoint).global_position_m[axisIndex[feature.axis]], feature.id
      ));
      observed = timeWeightedMean(values, samples.map((sample) => sample.timeMs));
    } else {
      const values = samples.map((sample) => {
        const a = findJoint(sample.skeleton, feature.jointA).global_position_m;
        const b = findJoint(sample.skeleton, feature.jointB).global_position_m;
        return finiteMeasurement(Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]), feature.id);
      });
      observed = timeWeightedMean(values, samples.map((sample) => sample.timeMs));
    }
    finiteMeasurement(observed, feature.id);
    return { id: feature.id, kind: feature.kind, observed, expectedMin: feature.expectedMin,
      expectedMax: feature.expectedMax, unit: feature.kind === "relative_joint_rotation_excursion_rad" || feature.kind === "relative_joint_rotation_path_length_rad" || feature.kind === "parent_child_local_rotation_excursion_rad" ? "radians" as const : "meters" as const,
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
