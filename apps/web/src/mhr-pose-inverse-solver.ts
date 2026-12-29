import * as THREE from "three";
import type { RigSkeleton } from "./rig-retargeter";
import type { MhrPoseParameter } from "./mhr-pose-influence";
import { mhrGlobalSkeletonToLocal, type MhrGlobalSkeleton } from "./mhr-skeleton-transforms";

export const MHR_RIG_TRANSFORM_CHANNELS = [
  "translation_x", "translation_y", "translation_z",
  "rotation_euler_x", "rotation_euler_y", "rotation_euler_z", "log2_scale"
] as const;
export type MhrRigTransformChannel = typeof MHR_RIG_TRANSFORM_CHANNELS[number];

export type MhrPoseSolveOptions = {
  regularization?: number;
  maxIterations?: number;
  tolerance?: number;
};
export type MhrPoseSolveResult = {
  model_parameters: number[];
  converged: boolean;
  iterations: number;
  target_channel_count: number;
  influenced_channel_count: number;
  residual_rms: number;
  residual_max: number;
  parameter_delta_l2: number;
  execution: "not_executed";
  model_status: "linear_influence_estimate";
  verification: "requires_mhr_deform_round_trip";
};

type SparseEntry = { row: number; coefficient: number };

function validateRigPair(rest: RigSkeleton, current: RigSkeleton): void {
  if (!rest || !current || !Array.isArray(rest.joints) || !Array.isArray(current.joints) ||
      rest.joints.length !== 127 || current.joints.length !== 127) {
    throw new Error("MHR pose solving requires matching 127-joint target rig skeletons");
  }
  const names = new Map<string, number>();
  rest.joints.forEach((joint, index) => {
    if (!joint || typeof joint.name !== "string" || !joint.name.trim() || names.has(joint.name) ||
        !Number.isInteger(joint.parentIndex) || joint.parentIndex < -1 ||
        joint.parentIndex >= rest.joints.length || joint.parentIndex === index ||
        !Array.isArray(joint.position) || joint.position.length !== 3 ||
        !joint.position.every(Number.isFinite) ||
        !Array.isArray(joint.quaternion) || joint.quaternion.length !== 4 ||
        !joint.quaternion.every(Number.isFinite) || Math.hypot(...joint.quaternion) < 1e-8 ||
        !Array.isArray(joint.scale) || joint.scale.length !== 3 ||
        !joint.scale.every(value => Number.isFinite(value) && value > 0)) {
      throw new Error(`MHR target rest rig has an invalid joint at index ${index}`);
    }
    names.set(joint.name, index);
    const pose = current.joints[index];
    if (!pose || pose.name !== joint.name || pose.parentIndex !== joint.parentIndex ||
        !Array.isArray(pose.position) || pose.position.length !== 3 ||
        !pose.position.every(Number.isFinite) ||
        !Array.isArray(pose.quaternion) || pose.quaternion.length !== 4 ||
        !pose.quaternion.every(Number.isFinite) || Math.hypot(...pose.quaternion) < 1e-8 ||
        !Array.isArray(pose.scale) || pose.scale.length !== 3 ||
        !pose.scale.every(value => Number.isFinite(value) && value > 0)) {
      throw new Error(`MHR target current rig does not match rest topology at joint ${joint.name}`);
    }
  });
  const roots = rest.joints.flatMap((joint, index) => joint.parentIndex === -1 ? [index] : []);
  if (roots.length !== 1) throw new Error("MHR target rig must contain exactly one root");
  const visited = new Uint8Array(rest.joints.length);
  for (let start = 0; start < rest.joints.length; start += 1) {
    if (visited[start] === 2) continue;
    const path: number[] = [];
    let cursor = start;
    while (cursor !== -1 && visited[cursor] !== 2) {
      if (visited[cursor] === 1) throw new Error("MHR target rig hierarchy contains a cycle");
      visited[cursor] = 1;
      path.push(cursor);
      cursor = rest.joints[cursor].parentIndex;
    }
    if (cursor === -1 && path[path.length - 1] !== roots[0]) {
      throw new Error("MHR target rig contains a joint disconnected from its root");
    }
    path.forEach(index => { visited[index] = 2; });
  }
}

function channelTargets(rest: RigSkeleton, current: RigSkeleton): {
  keys: string[];
  values: number[];
} {
  const keys: string[] = [];
  const values: number[] = [];
  for (let index = 0; index < rest.joints.length; index += 1) {
    const a = rest.joints[index];
    const b = current.joints[index];
    const prefix = a.name + "::";
    const deltaPosition = b.position.map((value, axis) => value - a.position[axis]);
    const restRotation = new THREE.Quaternion(...a.quaternion).normalize();
    const currentRotation = new THREE.Quaternion(...b.quaternion).normalize();
    const deltaRotation = restRotation.clone().invert().multiply(currentRotation).normalize();
    const euler = new THREE.Euler().setFromQuaternion(deltaRotation, "XYZ");
    const restScale = a.scale;
    const currentScale = b.scale;
    const scaleTolerance = 1e-5 * Math.max(1, ...currentScale);
    if (Math.max(...currentScale) - Math.min(...currentScale) > scaleTolerance ||
        Math.max(...restScale) - Math.min(...restScale) > 1e-5 * Math.max(1, ...restScale)) {
      throw new Error(`MHR pose solving supports uniform joint scale only: ${a.name}`);
    }
    const scaleDelta = Math.log2(currentScale[0] / restScale[0]);
    const channelValues = [
      ...deltaPosition, euler.x, euler.y, euler.z, scaleDelta
    ];
    for (let channelIndex = 0; channelIndex < MHR_RIG_TRANSFORM_CHANNELS.length; channelIndex += 1) {
      keys.push(prefix + MHR_RIG_TRANSFORM_CHANNELS[channelIndex]);
      values.push(channelValues[channelIndex]);
    }
  }
  return { keys, values };
}

/**
 * Estimate bounded MHR pose coefficients for an explicitly retargeted 127-joint
 * local rig pose. The asset-derived influence matrix is linear in seven local
 * transform channels; this is a bounded least-squares estimate, not inference.
 */
export function solveMhrPoseParametersFromRigPose(input: {
  parameters: MhrPoseParameter[];
  targetRest: RigSkeleton;
  targetCurrent: RigSkeleton;
  baseline?: number[];
  options?: MhrPoseSolveOptions;
}): MhrPoseSolveResult {
  validateRigPair(input.targetRest, input.targetCurrent);
  if (!Array.isArray(input.parameters) || input.parameters.length !== 204 ||
      input.parameters.some((parameter, index) => !parameter || parameter.index !== index)) {
    throw new Error("MHR pose solver requires exactly 204 ordered pose parameter metadata entries");
  }
  const baseline = input.baseline ? [...input.baseline] : Array(204).fill(0);
  if (baseline.length !== 204 || !baseline.every(Number.isFinite)) {
    throw new Error("MHR pose solver baseline must contain exactly 204 finite values");
  }
  const regularization = input.options?.regularization ?? 1e-5;
  const maxIterations = input.options?.maxIterations ?? 2000;
  const tolerance = input.options?.tolerance ?? 1e-8;
  if (!Number.isFinite(regularization) || regularization <= 0 ||
      !Number.isSafeInteger(maxIterations) || maxIterations < 1 || maxIterations > 10000 ||
      !Number.isFinite(tolerance) || tolerance <= 0) {
    throw new Error("MHR pose solver iteration and regularization options are invalid");
  }

  const target = channelTargets(input.targetRest, input.targetCurrent);
  if (!target.values.every(Number.isFinite)) {
    throw new Error("MHR target rig channel deltas exceed the finite numeric range");
  }
  const rowByKey = new Map(target.keys.map((key, index) => [key, index]));
  const columns: SparseEntry[][] = Array.from({ length: 204 }, () => []);
  const targetJointNames = new Set(input.targetRest.joints.map(joint => joint.name));
  const lower = Array(204).fill(0) as number[];
  const upper = Array(204).fill(0) as number[];
  const enabled = Array(204).fill(false) as boolean[];

  for (const parameter of input.parameters) {
    if (typeof parameter.name !== "string" || !parameter.name.trim() || parameter.name.length > 128 ||
        !Number.isFinite(parameter.value) || typeof parameter.bounded !== "boolean" ||
        (parameter.bounded && (typeof parameter.min !== "number" || typeof parameter.max !== "number" ||
          !Number.isFinite(parameter.min) || !Number.isFinite(parameter.max) || parameter.min > parameter.max)) ||
        (!parameter.bounded && (parameter.min !== null || parameter.max !== null)) ||
        !Array.isArray(parameter.joints) || !Array.isArray(parameter.joint_influences) ||
        parameter.joints.length !== parameter.joint_influences.length) {
      throw new Error(`MHR pose parameter metadata is invalid at index ${parameter.index}`);
    }
    if (parameter.bounded) {
      lower[parameter.index] = parameter.min!;
      upper[parameter.index] = parameter.max!;
      enabled[parameter.index] = true;
      if (baseline[parameter.index] < lower[parameter.index] || baseline[parameter.index] > upper[parameter.index]) {
        throw new Error(`MHR baseline parameter ${parameter.index} is outside its asset-declared range`);
      }
    }
    const seenJoints = new Set<string>();
    for (let influenceIndex = 0; influenceIndex < parameter.joint_influences.length; influenceIndex += 1) {
      const influence = parameter.joint_influences[influenceIndex];
      if (!influence || influence.joint !== parameter.joints[influenceIndex] ||
          !targetJointNames.has(influence.joint) || seenJoints.has(influence.joint) ||
          !Array.isArray(influence.channels) || influence.channels.length === 0) {
        throw new Error(`MHR pose parameter ${parameter.index} has an invalid joint influence`);
      }
      seenJoints.add(influence.joint);
      const seenChannels = new Set<string>();
      for (const channel of influence.channels) {
        if (!channel || !MHR_RIG_TRANSFORM_CHANNELS.includes(channel.channel as MhrRigTransformChannel) ||
            seenChannels.has(channel.channel) || !Number.isFinite(channel.coefficient) || channel.coefficient === 0 ||
            !Number.isFinite(channel.coefficient * channel.coefficient)) {
          throw new Error(`MHR pose parameter ${parameter.index} has an invalid transform channel coefficient`);
        }
        seenChannels.add(channel.channel);
        const row = rowByKey.get(influence.joint + "::" + channel.channel);
        if (row === undefined) throw new Error("MHR pose influence references an unknown rig channel");
        columns[parameter.index].push({ row, coefficient: channel.coefficient });
      }
    }
  }

  const values = [...baseline];
  const residual = [...target.values];
  columns.forEach((entries, parameterIndex) => {
    for (const entry of entries) residual[entry.row] -= entry.coefficient * baseline[parameterIndex];
  });
  if (!residual.every(Number.isFinite)) {
    throw new Error("MHR pose baseline produces non-finite target residuals");
  }
  const denominators = columns.map(entries =>
    entries.reduce((sum, entry) => sum + entry.coefficient * entry.coefficient, 0) + regularization
  );
  if (!denominators.every(value => Number.isFinite(value) && value > 0)) {
    throw new Error("MHR pose influence matrix exceeds the finite numeric range");
  }

  let iterations = 0;
  let converged = false;
  for (; iterations < maxIterations; iterations += 1) {
    let maxChange = 0;
    for (let parameterIndex = 0; parameterIndex < 204; parameterIndex += 1) {
      if (!enabled[parameterIndex] || columns[parameterIndex].length === 0) continue;
      let gradient = -regularization * (values[parameterIndex] - baseline[parameterIndex]);
      for (const entry of columns[parameterIndex]) {
        gradient += entry.coefficient * residual[entry.row];
      }
      if (!Number.isFinite(gradient)) {
        throw new Error("MHR pose solver produced a non-finite parameter gradient");
      }
      const next = Math.max(lower[parameterIndex], Math.min(upper[parameterIndex],
        values[parameterIndex] + gradient / denominators[parameterIndex]));
      if (!Number.isFinite(next)) {
        throw new Error("MHR pose solver produced a non-finite parameter value");
      }
      const change = next - values[parameterIndex];
      if (change === 0) continue;
      values[parameterIndex] = next;
      maxChange = Math.max(maxChange, Math.abs(change));
      for (const entry of columns[parameterIndex]) {
        residual[entry.row] -= entry.coefficient * change;
        if (!Number.isFinite(residual[entry.row])) {
          throw new Error("MHR pose solver produced a non-finite residual");
        }
      }
    }
    if (maxChange <= tolerance) {
      converged = true;
      iterations += 1;
      break;
    }
  }

  const influencedRows = new Set(columns.flatMap(entries => entries.map(entry => entry.row)));
  const squaredError = residual.reduce((sum, value) => sum + value * value, 0);
  const residualMax = residual.reduce((maximum, value) => Math.max(maximum, Math.abs(value)), 0);
  const parameterDeltaL2 = Math.sqrt(values.reduce((sum, value, index) =>
    sum + (value - baseline[index]) ** 2, 0));
  const residualRms = Math.sqrt(squaredError / Math.max(1, target.values.length));
  if (![squaredError, residualMax, parameterDeltaL2, residualRms].every(Number.isFinite) ||
      !values.every(Number.isFinite)) {
    throw new Error("MHR pose solver result exceeds the finite numeric range");
  }

  return {
    model_parameters: values,
    converged,
    iterations,
    target_channel_count: target.values.length,
    influenced_channel_count: influencedRows.size,
    residual_rms: residualRms,
    residual_max: residualMax,
    parameter_delta_l2: parameterDeltaL2,
    execution: "not_executed",
    model_status: "linear_influence_estimate",
    verification: "requires_mhr_deform_round_trip"
  };
}


export type MhrPoseRoundTripMetrics = {
  joint_count: number;
  position_rms_m: number;
  position_max_m: number;
  rotation_max_degrees: number;
  scale_max_abs: number;
  verification: "measured_from_mhr_deform_response";
};

/** Compare an actual MHR inference skeleton with the requested retargeted local rig pose. */
export function measureMhrPoseRoundTrip(
  target: RigSkeleton,
  actualGlobalSkeleton: MhrGlobalSkeleton
): MhrPoseRoundTripMetrics {
  validateRigPair(target, target);
  const actual = mhrGlobalSkeletonToLocal(actualGlobalSkeleton);
  if (actual.length !== target.joints.length) {
    throw new Error("MHR deform response joint count does not match the requested target rig");
  }
  let squaredPositionError = 0;
  let maxPositionError = 0;
  let maxRotationError = 0;
  let maxScaleError = 0;
  for (let index = 0; index < target.joints.length; index += 1) {
    const expected = target.joints[index];
    const observed = actual[index];
    if (observed.name !== expected.name || observed.parent_index !== expected.parentIndex) {
      throw new Error(`MHR deform response rig identity or hierarchy differs at joint ${index}`);
    }
    const positionError = new THREE.Vector3(...observed.local_position_m)
      .distanceTo(new THREE.Vector3(...expected.position));
    squaredPositionError += positionError * positionError;
    maxPositionError = Math.max(maxPositionError, positionError);
    const expectedRotation = new THREE.Quaternion(...expected.quaternion).normalize();
    const observedRotation = new THREE.Quaternion(...observed.local_rotation_xyzw).normalize();
    maxRotationError = Math.max(maxRotationError,
      expectedRotation.angleTo(observedRotation) * 180 / Math.PI);
    maxScaleError = Math.max(maxScaleError,
      Math.abs(observed.local_scale - expected.scale[0]));
    const scaleTolerance = 1e-5 * Math.max(1, ...expected.scale);
    if (Math.max(...expected.scale) - Math.min(...expected.scale) > scaleTolerance) {
      throw new Error(`Requested target pose contains non-uniform scale at joint ${expected.name}`);
    }
  }
  return {
    joint_count: actual.length,
    position_rms_m: Math.sqrt(squaredPositionError / actual.length),
    position_max_m: maxPositionError,
    rotation_max_degrees: maxRotationError,
    scale_max_abs: maxScaleError,
    verification: "measured_from_mhr_deform_response"
  };
}
