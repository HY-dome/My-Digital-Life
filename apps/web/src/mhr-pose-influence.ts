import type { MhrRigMetadata } from "./mhr-rig-metadata";

export type MhrPoseParameter = {
  index: number;
  name: string;
  label: string;
  category: string;
  min: number | null;
  max: number | null;
  bounded: boolean;
  value: number;
  joints: string[];
  joint_influences: Array<{
    joint: string;
    channels: Array<{ channel: string; coefficient: number }>;
  }>;
};

const TRANSFORM_CHANNELS = new Set([
  "translation_x", "translation_y", "translation_z",
  "rotation_euler_x", "rotation_euler_y", "rotation_euler_z", "log2_scale"
]);

function record(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function nonEmptyString(value: unknown): value is string {
  return typeof value === "string" && value.trim().length > 0;
}

/** Validate asset-derived parameter-to-rig influence metadata, not anatomy or muscle action. */
export function validateMhrPoseInfluenceMetadata(
  value: unknown,
  rig: MhrRigMetadata
): MhrPoseParameter[] {
  if (!Array.isArray(value) || value.length !== 204) {
    throw new Error("MHR runtime must return exactly 204 pose parameters");
  }
  const rigNames = new Set(rig.rig_joints.map((joint) => joint.name));
  const parameterNames = new Set<string>();
  const result: MhrPoseParameter[] = [];

  for (let index = 0; index < 204; index += 1) {
    const raw = value[index];
    if (!record(raw) || raw.index !== index ||
        !nonEmptyString(raw.name) || parameterNames.has(raw.name) ||
        !nonEmptyString(raw.label) || !nonEmptyString(raw.category) ||
        typeof raw.bounded !== "boolean" || typeof raw.value !== "number" ||
        !Number.isFinite(raw.value)) {
      throw new Error(`MHR runtime returned invalid pose parameter metadata at index ${index}`);
    }
    parameterNames.add(raw.name);
    const validRange = raw.bounded
      ? typeof raw.min === "number" && typeof raw.max === "number" &&
        Number.isFinite(raw.min) && Number.isFinite(raw.max) && raw.min <= raw.max
      : raw.min === null && raw.max === null;
    if (!validRange || !Array.isArray(raw.joints) ||
        !Array.isArray(raw.joint_influences) ||
        raw.joint_influences.length !== raw.joints.length) {
      throw new Error(`MHR runtime returned invalid pose parameter range or influence list at index ${index}`);
    }

    const joints: string[] = [];
    const seenJoints = new Set<string>();
    for (let jointIndex = 0; jointIndex < raw.joints.length; jointIndex += 1) {
      const joint = raw.joints[jointIndex];
      if (!nonEmptyString(joint) || !rigNames.has(joint) || seenJoints.has(joint)) {
        throw new Error(`MHR pose parameter ${index} references an unknown or duplicate rig joint`);
      }
      seenJoints.add(joint);
      joints.push(joint);
    }

    const jointInfluences: MhrPoseParameter["joint_influences"] = [];
    for (let influenceIndex = 0; influenceIndex < raw.joint_influences.length; influenceIndex += 1) {
      const rawInfluence = raw.joint_influences[influenceIndex];
      if (!record(rawInfluence) || rawInfluence.joint !== joints[influenceIndex] ||
          !Array.isArray(rawInfluence.channels) || rawInfluence.channels.length === 0) {
        throw new Error(`MHR runtime returned invalid joint influence for pose parameter ${index}`);
      }
      const seenChannels = new Set<string>();
      const channels: MhrPoseParameter["joint_influences"][number]["channels"] = [];
      for (let channelIndex = 0; channelIndex < rawInfluence.channels.length; channelIndex += 1) {
        const rawChannel = rawInfluence.channels[channelIndex];
        if (!record(rawChannel) || typeof rawChannel.channel !== "string" ||
            !TRANSFORM_CHANNELS.has(rawChannel.channel) || seenChannels.has(rawChannel.channel) ||
            typeof rawChannel.coefficient !== "number" ||
            !Number.isFinite(rawChannel.coefficient) || rawChannel.coefficient === 0) {
          throw new Error(`MHR runtime returned invalid transform channel for pose parameter ${index}`);
        }
        seenChannels.add(rawChannel.channel);
        channels.push({ channel: rawChannel.channel, coefficient: rawChannel.coefficient });
      }
      jointInfluences.push({ joint: joints[influenceIndex], channels });
    }

    result.push({
      index,
      name: raw.name,
      label: raw.label,
      category: raw.category,
      min: raw.min as number | null,
      max: raw.max as number | null,
      bounded: raw.bounded,
      value: raw.value,
      joints,
      joint_influences: jointInfluences
    });
  }
  return result;
}

export type MhrJointPoseInfluence = {
  parameter_index: number;
  parameter_name: string;
  category: string;
  channels: Array<{ channel: string; coefficient: number }>;
};

/** Build a reverse lookup from each rig joint to the model parameters that affect it. */
export function buildMhrJointPoseInfluenceIndex(
  parameters: MhrPoseParameter[]
): Map<string, MhrJointPoseInfluence[]> {
  const index = new Map<string, MhrJointPoseInfluence[]>();
  for (const parameter of parameters) {
    for (const influence of parameter.joint_influences) {
      const entries = index.get(influence.joint) ?? [];
      entries.push({
        parameter_index: parameter.index,
        parameter_name: parameter.name,
        category: parameter.category,
        channels: influence.channels.map((channel) => ({
          channel: channel.channel,
          coefficient: channel.coefficient
        }))
      });
      index.set(influence.joint, entries);
    }
  }
  return index;
}
