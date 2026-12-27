import type { SkeletonJointDefinition } from "./human-skeleton-hierarchy";
import type { RigSkeleton } from "./rig-retargeter";
import type { RevoluteSkeletonActuator } from "./human-revolute-skeleton-forward-kinematics";
import { auditMhrBiomechanicalJointMappings, type MhrBiomechanicalJointMapping, type MhrJointMappingAudit } from "./mhr-biomechanical-joint-mapping-audit";
import { createMhrNativeSimulationSkeleton } from "./mhr-native-simulation-rig";

function rotateVectorByQuaternion(
  vector: { x: number; y: number; z: number },
  quaternion: [number, number, number, number]
): { x: number; y: number; z: number } {
  const [x, y, z, w] = quaternion;
  const qNorm = Math.hypot(x, y, z, w);
  if (!Number.isFinite(qNorm) || Math.abs(qNorm - 1) > 1e-3) {
    throw new Error("坐标基变换四元数必须是归一化有限向量");
  }
  const qx = x / qNorm, qy = y / qNorm, qz = z / qNorm;
  const tx = 2 * (qy * vector.z - qz * vector.y);
  const ty = 2 * (qz * vector.x - qx * vector.z);
  const tz = 2 * (qx * vector.y - qy * vector.x);
  return {
    x: vector.x + w * tx + (qy * tz - qz * ty),
    y: vector.y + w * ty + (qz * tx - qx * tz),
    z: vector.z + w * tz + (qx * ty - qy * tx)
  };
}

/**
 * Converts an independently audited source-coordinate angle set into explicit
 * actuators on the MHR-native simulation rig. The caller supplies every
 * correspondence, limit, axis and source-to-target local basis transform.
 * No anatomical correspondence or coordinate transform is inferred.
 */
export function createMhrNativeActuatorsFromAuditedMappings(input: {
  sourceSkeleton: SkeletonJointDefinition[];
  targetMhrRig: RigSkeleton;
  mappings: MhrBiomechanicalJointMapping[];
  sourceAnglesRadians: Record<string, number>;
}): {
  audit: MhrJointMappingAudit;
  targetSkeleton: SkeletonJointDefinition[];
  rigJointNames: Record<string, string>;
  actuators: RevoluteSkeletonActuator[];
  sourceCoordinateOrder: string[];
  targetCoordinateOrder: string[];
  model_status: "sandbox_estimate";
  execution: "not_executed";
  assumptions: string[];
} {
  const audit = auditMhrBiomechanicalJointMappings({
    sourceSkeleton: input.sourceSkeleton,
    targetMhrRig: input.targetMhrRig,
    mappings: input.mappings
  });
  if (audit.status !== "ready" || audit.verifiedMappingCount !== audit.mappingCount || audit.mappingCount === 0) {
    throw new Error("MHR 生物力学映射未完整通过来源、拓扑、坐标基和独立验证审核：" + audit.issues.map(issue => issue.message).join("；"));
  }
  if (!input.sourceAnglesRadians || typeof input.sourceAnglesRadians !== "object" ||
      Array.isArray(input.sourceAnglesRadians)) {
    throw new Error("必须提供源关节角度字典");
  }

  const native = createMhrNativeSimulationSkeleton(input.targetMhrRig);
  const targetIds = new Set(native.skeleton.map(joint => joint.joint_id));
  const actuators: RevoluteSkeletonActuator[] = [];
  const sourceCoordinateOrder: string[] = [];
  const targetCoordinateOrder: string[] = [];

  for (const mapping of audit.mappings) {
    const angle = input.sourceAnglesRadians[mapping.sourceJointId];
    if (typeof angle !== "number" || !Number.isFinite(angle)) {
      throw new Error(`缺少有限的源关节角度：${mapping.sourceJointId}`);
    }
    if (angle < mapping.minimumAngleRadians - 1e-9 || angle > mapping.maximumAngleRadians + 1e-9) {
      throw new Error(`源关节角度超出审核限位：${mapping.sourceJointId}`);
    }
    const targetJointId = `mhr:${mapping.targetMhrJointName}`;
    if (!targetIds.has(targetJointId)) {
      throw new Error(`MHR 原生模拟骨架缺少目标关节：${mapping.targetMhrJointName}`);
    }
    const axis = rotateVectorByQuaternion(mapping.axisLocal, mapping.sourceToTargetBasis);
    const axisLength = Math.hypot(axis.x, axis.y, axis.z);
    if (!Number.isFinite(axisLength) || axisLength < 1e-8) {
      throw new Error(`映射后的 MHR 局部旋转轴无效：${mapping.targetMhrJointName}`);
    }
    actuators.push({
      joint_id: targetJointId,
      axis_local: { x: axis.x / axisLength, y: axis.y / axisLength, z: axis.z / axisLength },
      angle_radians: angle,
      minimum_angle_radians: mapping.minimumAngleRadians,
      maximum_angle_radians: mapping.maximumAngleRadians
    });
    sourceCoordinateOrder.push(mapping.sourceJointId);
    targetCoordinateOrder.push(targetJointId);
  }

  return {
    audit,
    targetSkeleton: native.skeleton,
    rigJointNames: native.rigJointNames,
    actuators,
    sourceCoordinateOrder,
    targetCoordinateOrder,
    model_status: "sandbox_estimate",
    execution: "not_executed",
    assumptions: [
      "所有源关节与 MHR 目标关节对应关系必须由调用者显式提供并通过来源及独立验证审核。",
      "sourceToTargetBasis 是从源关节局部坐标到目标 MHR 关节局部坐标的单位四元数；本桥接仅用它旋转局部轴向量。",
      "角度按审核映射的同一广义坐标值传递；正方向与轴向定义共同决定旋转方向，不自动拟合比例或偏置。",
      "目标骨架由输入的 MHR 原生 127 关节 Rig 建立；不将其他 GLB 或未知骨架视为 MHR。",
      "本函数只生成 MHR 原生 RevoluteSkeletonActuator 配置，不执行动力学积分、不生成动作，也不调用视口或真实权重 runtime。"
    ]
  };
}
