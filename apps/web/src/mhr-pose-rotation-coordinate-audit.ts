import type { MhrPoseParameter } from "./mhr-pose-influence";

export type MhrPoseRotationChannel = "rotation_euler_x" | "rotation_euler_y" | "rotation_euler_z";
export type MhrPoseCoordinateAuditEntry = {
  parameter_index: number;
  parameter_name: string;
  category: string;
  bounded: boolean;
  parameter_range: { min: number; max: number } | null;
  affected_joint_names: string[];
  classification:
    | "direct_single_joint_rotation_channel"
    | "coupled_multiple_joints"
    | "mixed_or_multiple_transform_channels"
    | "translation_or_scale_only"
    | "no_rig_influence";
  rotation_channel: MhrPoseRotationChannel | null;
  euler_basis_axis_local: [number, number, number] | null;
  transform_coefficient: number | null;
  dynamics_actuator_ready: false;
  review_status: "requires_asset_and_anatomy_review";
  reason: string;
};

const ROTATION_AXES: Record<MhrPoseRotationChannel, [number, number, number]> = {
  rotation_euler_x: [1, 0, 0],
  rotation_euler_y: [0, 1, 0],
  rotation_euler_z: [0, 0, 1]
};

/**
 * Audits MHR's asset-derived parameter transform into conservative model-space
 * coordinate candidates. It never promotes an MHR Euler channel to a physical
 * anatomical revolute actuator: Euler order, coupling, limits and anatomy still
 * require independent review and calibration.
 */
export function auditMhrPoseRotationCoordinates(
  parameters: MhrPoseParameter[]
): MhrPoseCoordinateAuditEntry[] {
  if (!Array.isArray(parameters) || parameters.length !== 204) {
    throw new Error("MHR pose coordinate audit requires exactly 204 asset-derived parameters");
  }
  const seenIndices = new Set<number>();
  const seenNames = new Set<string>();
  return parameters.map((parameter, position) => {
    if (!parameter || parameter.index !== position ||
        typeof parameter.name !== "string" || !parameter.name.trim() ||
        seenIndices.has(parameter.index) || seenNames.has(parameter.name) ||
        typeof parameter.bounded !== "boolean" ||
        !Array.isArray(parameter.joints) || !Array.isArray(parameter.joint_influences) ||
        parameter.joints.length !== parameter.joint_influences.length) {
      throw new Error(`Invalid MHR pose parameter audit input at index ${position}`);
    }
    seenIndices.add(parameter.index);
    seenNames.add(parameter.name);
    const range = parameter.bounded &&
      typeof parameter.min === "number" && typeof parameter.max === "number" &&
      Number.isFinite(parameter.min) && Number.isFinite(parameter.max) &&
      parameter.min < parameter.max
      ? { min: parameter.min, max: parameter.max }
      : null;
    const joints = parameter.joint_influences;
    let classification: MhrPoseCoordinateAuditEntry["classification"];
    let rotationChannel: MhrPoseRotationChannel | null = null;
    let axis: [number, number, number] | null = null;
    let coefficient: number | null = null;
    let reason: string;

    if (joints.length === 0) {
      classification = "no_rig_influence";
      reason = "该参数没有直接影响任何 MHR 骨架关节。";
    } else if (joints.length > 1) {
      classification = "coupled_multiple_joints";
      reason = "该参数同时影响多个关节，不能视为单关节广义坐标。";
    } else {
      const channels = joints[0]?.channels;
      if (!Array.isArray(channels) || channels.length === 0 ||
          channels.some(item => !item || typeof item.channel !== "string" ||
            !Number.isFinite(item.coefficient) || item.coefficient === 0)) {
        throw new Error(`Invalid MHR transform-channel influence at parameter ${position}`);
      }
      if (channels.length === 1 &&
          (channels[0].channel === "rotation_euler_x" ||
           channels[0].channel === "rotation_euler_y" ||
           channels[0].channel === "rotation_euler_z")) {
        classification = "direct_single_joint_rotation_channel";
        rotationChannel = channels[0].channel;
        axis = [...ROTATION_AXES[rotationChannel]];
        coefficient = channels[0].coefficient;
        reason = range
          ? "单参数、单关节、单 Euler 旋转通道；仅是模型局部坐标候选，仍需确认 Euler 组合顺序、参数单位、限位语义及解剖轴。"
          : "虽为单关节单旋转通道，但资产未提供有效有限范围；禁止用作有界动力学执行器。";
      } else if (channels.every(item =>
        item.channel === "translation_x" || item.channel === "translation_y" ||
        item.channel === "translation_z" || item.channel === "log2_scale")) {
        classification = "translation_or_scale_only";
        reason = "该参数只影响平移或比例，不是旋转自由度。";
      } else {
        classification = "mixed_or_multiple_transform_channels";
        reason = "该参数同时影响多个变换通道，不能直接等价为单一转轴。";
      }
    }

    return {
      parameter_index: parameter.index,
      parameter_name: parameter.name,
      category: parameter.category,
      bounded: parameter.bounded,
      parameter_range: range,
      affected_joint_names: parameter.joints.slice(),
      classification,
      rotation_channel: rotationChannel,
      euler_basis_axis_local: axis,
      transform_coefficient: coefficient,
      dynamics_actuator_ready: false,
      review_status: "requires_asset_and_anatomy_review",
      reason
    };
  });
}
