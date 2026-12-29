import {
  validateMhrMotionClip,
  type MhrMotionClip
} from "./mhr-motion-timeline";
import type { MhrPoseParameter } from "./mhr-pose-influence";

export type MhrRigChannelName =
  | "translation_x" | "translation_y" | "translation_z"
  | "rotation_euler_x" | "rotation_euler_y" | "rotation_euler_z"
  | "log2_scale";

export type MhrRigChannelTrajectory = {
  jointIndex: number;
  jointName: string;
  channel: MhrRigChannelName;
  unit: "meters" | "radians" | "log2-scale";
  rmsDelta: number;
  maxAbsDelta: number;
  rmsVelocityPerSecond: number;
  maxAbsVelocityPerSecond: number;
  peakIntervalIndex: number | null;
};

export type MhrMotionRigProjection = {
  frameCount: number;
  intervalCount: number;
  sampledDurationMs: number;
  affectedJointCount: number;
  affectedChannelCount: number;
  topChannels: MhrRigChannelTrajectory[];
  projection: "asset-derived-linear-rig-local-transform-estimate";
  verification: "not_verified_against_deform_response";
  interpretation: "not_global_joint_kinematics_or_biomechanical_quality";
};

type RigJointName = { index: number; name: string };

const CHANNELS: readonly MhrRigChannelName[] = [
  "translation_x", "translation_y", "translation_z",
  "rotation_euler_x", "rotation_euler_y", "rotation_euler_z", "log2_scale"
];

function unitFor(channel: MhrRigChannelName): MhrRigChannelTrajectory["unit"] {
  if (channel.startsWith("translation_")) return "meters";
  if (channel.startsWith("rotation_euler_")) return "radians";
  return "log2-scale";
}

function validateInputs(
  clip: MhrMotionClip,
  parameters: MhrPoseParameter[],
  joints: RigJointName[]
): void {
  validateMhrMotionClip(clip);
  if (!Array.isArray(parameters) || parameters.length !== 204 ||
      parameters.some((parameter, index) => !parameter || parameter.index !== index ||
        typeof parameter.name !== "string" || !parameter.name.trim() ||
        !Array.isArray(parameter.joint_influences))) {
    throw new Error("MHR rig-channel projection requires 204 ordered asset-derived pose parameters");
  }
  if (!Array.isArray(joints) || joints.length !== 127 ||
      joints.some((joint, index) => !joint || joint.index !== index ||
        typeof joint.name !== "string" || !joint.name.trim()) ||
      new Set(joints.map((joint) => joint.name)).size !== 127) {
    throw new Error("MHR rig-channel projection requires the exact 127-joint runtime rig");
  }
  const names = new Set(joints.map((joint) => joint.name));
  for (const parameter of parameters) {
    for (const influence of parameter.joint_influences) {
      if (!influence || !names.has(influence.joint) || !Array.isArray(influence.channels)) {
        throw new Error(`MHR parameter ${parameter.index} contains an unknown rig-joint influence`);
      }
      for (const channel of influence.channels) {
        if (!channel || !CHANNELS.includes(channel.channel as MhrRigChannelName) ||
            typeof channel.coefficient !== "number" || !Number.isFinite(channel.coefficient) ||
            channel.coefficient === 0) {
          throw new Error(`MHR parameter ${parameter.index} contains an invalid rig-channel coefficient`);
        }
      }
    }
  }
}

function analyzeTrajectory(
  values: number[],
  jointIndex: number,
  jointName: string,
  channel: MhrRigChannelName,
  times: number[]
): MhrRigChannelTrajectory | null {
  let squaredDeltaSum = 0;
  let squaredVelocitySum = 0;
  let maxAbsDelta = 0;
  let maxAbsVelocityPerSecond = 0;
  let peakIntervalIndex: number | null = null;
  let count = 0;
  for (let index = 0; index < values.length - 1; index += 1) {
    const delta = values[index + 1] - values[index];
    const durationSeconds = (times[index + 1] - times[index]) / 1000;
    const velocity = Math.abs(delta) / durationSeconds;
    squaredDeltaSum += delta * delta;
    squaredVelocitySum += velocity * velocity;
    count += 1;
    maxAbsDelta = Math.max(maxAbsDelta, Math.abs(delta));
    if (velocity > maxAbsVelocityPerSecond) {
      maxAbsVelocityPerSecond = velocity;
      peakIntervalIndex = index;
    }
  }
  if (maxAbsDelta === 0) return null;
  return {
    jointIndex, jointName, channel, unit: unitFor(channel),
    rmsDelta: Math.sqrt(squaredDeltaSum / count),
    maxAbsDelta,
    rmsVelocityPerSecond: Math.sqrt(squaredVelocitySum / count),
    maxAbsVelocityPerSecond,
    peakIntervalIndex
  };
}

/**
 * Projects MHR pose coefficients through the asset-provided linear transform
 * influence matrix into estimated rig-local translation/Euler/log-scale channels.
 * It does not evaluate the nonlinear model, global skeleton, contacts, or anatomy.
 */
export function analyzeMhrMotionRigProjection(input: {
  clip: MhrMotionClip;
  parameters: MhrPoseParameter[];
  joints: RigJointName[];
}): MhrMotionRigProjection {
  const { clip, parameters, joints } = input;
  validateInputs(clip, parameters, joints);
  const frames = clip.keyframes;
  const times = frames.map((frame) => frame.timeMs);
  const trajectories: MhrRigChannelTrajectory[] = [];
  const affectedJoints = new Set<number>();

  for (const joint of joints) {
    for (const channel of CHANNELS) {
      const values = frames.map((frame) => {
        let projected = 0;
        for (const parameter of parameters) {
          const coefficient = frame.modelParameters[parameter.index];
          if (coefficient === 0) continue;
          for (const influence of parameter.joint_influences) {
            if (influence.joint !== joint.name) continue;
            for (const channelInfluence of influence.channels) {
              if (channelInfluence.channel === channel) {
                projected += coefficient * channelInfluence.coefficient;
              }
            }
          }
        }
        if (!Number.isFinite(projected)) {
          throw new Error("MHR rig-local transform projection produced a non-finite value");
        }
        return projected;
      });
      const result = analyzeTrajectory(values, joint.index, joint.name, channel, times);
      if (result) {
        trajectories.push(result);
        affectedJoints.add(joint.index);
      }
    }
  }

  trajectories.sort((left, right) =>
    right.maxAbsVelocityPerSecond - left.maxAbsVelocityPerSecond ||
    right.maxAbsDelta - left.maxAbsDelta ||
    left.jointIndex - right.jointIndex
  );

  return {
    frameCount: frames.length,
    intervalCount: frames.length - 1,
    sampledDurationMs: times[times.length - 1] - times[0],
    affectedJointCount: affectedJoints.size,
    affectedChannelCount: trajectories.length,
    topChannels: trajectories.slice(0, 8),
    projection: "asset-derived-linear-rig-local-transform-estimate",
    verification: "not_verified_against_deform_response",
    interpretation: "not_global_joint_kinematics_or_biomechanical_quality"
  };
}
