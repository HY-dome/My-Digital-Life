import type { HillMuscleForceResult } from "./human-muscle-force-model";
import { buildReviewedHumanMuscleTopology, type HumanMuscleStructuralTopology } from "./human-muscle-topology";
import { validateHumanAnatomyGraph, type HumanAnatomyGraph } from "./human-anatomy-graph";

export type ReviewedMuscleMomentArm = {
  muscle_id: string;
  joint_id: string;
  signed_moment_arm_m: number;
  review_status: "reviewed";
  source_url: string;
  source_title: string;
  source_license: string;
  source_evidence: string;
  reviewer: string;
  measurement_method: string;
  population: string;
  measurement_condition: {
    joint_angle_radians: number;
    musculotendon_length_m: number;
    joint_angle_tolerance_radians: number;
    musculotendon_length_tolerance_m: number;
  };
};

export type JointMusclePoseCondition = {
  joint_angle_radians: number;
  musculotendon_length_by_muscle_m: Record<string, number>;
};

export type JointMuscleForceInput = { muscle_id: string; force: HillMuscleForceResult };
export type JointMuscleTorqueResult = {
  joint_id: string;
  net_torque_newton_meters: number;
  positive_torque_newton_meters: number;
  negative_torque_newton_meters: number;
  contributions: Array<{ muscle_id: string; tendon_force_newtons: number; signed_moment_arm_m: number; torque_newton_meters: number }>;
  model_status: "sandbox_estimate";
  assumptions: string[];
};

function requireFiniteRange(value: number, min: number, max: number, label: string): void {
  if (!Number.isFinite(value) || value < min || value > max) throw new Error(`${label}必须在 ${min} 到 ${max} 之间`);
}

const MAX_MUSCLE_ENTRIES = 512;

function validateUniqueIdentifiers(values: unknown, label: string): values is string[] {
  if (!Array.isArray(values) || values.some((value) => typeof value !== "string" || !value.trim()) ||
      new Set(values).size !== values.length) {
    throw new Error(`${label}不能为空或重复`);
  }
  return true;
}

/**
 * Sum signed muscle torques using explicitly supplied, reviewed moment arms.
 * Moment arms are never inferred from muscle names, endpoints, or joint geometry.
 * This is a quasi-static sandbox calculation, not a complete joint dynamics solver.
 */
export function evaluateReviewedJointMuscleTorque(
  jointId: string,
  topology: HumanMuscleStructuralTopology[],
  forces: JointMuscleForceInput[],
  momentArms: ReviewedMuscleMomentArm[],
  anatomyGraph: HumanAnatomyGraph,
  pose: JointMusclePoseCondition
): JointMuscleTorqueResult {
  if (!jointId.trim()) throw new Error("关节标识不能为空");
  if (topology.length > MAX_MUSCLE_ENTRIES || forces.length > MAX_MUSCLE_ENTRIES || momentArms.length > MAX_MUSCLE_ENTRIES) {
    throw new Error(`单次肌肉力矩计算的拓扑、肌力和力臂记录均不得超过 ${MAX_MUSCLE_ENTRIES} 项`);
  }
  if (!Number.isFinite(pose.joint_angle_radians) || !pose.musculotendon_length_by_muscle_m ||
      typeof pose.musculotendon_length_by_muscle_m !== "object" || Array.isArray(pose.musculotendon_length_by_muscle_m)) {
    throw new Error("目标关节姿态条件无效");
  }
  const validatedGraph = validateHumanAnatomyGraph(anatomyGraph);
  const graphTopology = new Map(buildReviewedHumanMuscleTopology(validatedGraph).map((item) => [item.muscle_id, item]));
  const topologyByMuscle = new Map<string, HumanMuscleStructuralTopology>();
  for (const item of topology) {
    if (!item.muscle_id.trim() || topologyByMuscle.has(item.muscle_id)) {
      throw new Error(`肌肉结构拓扑标识为空或重复：${item.muscle_id}`);
    }
    if (item.topology_status !== "structurally_connected" && item.topology_status !== "incomplete") {
      throw new Error(`肌肉结构拓扑状态无效：${item.muscle_id}`);
    }
    validateUniqueIdentifiers(item.origin_bone_ids, `肌肉起点骨骼列表（${item.muscle_id}）`);
    validateUniqueIdentifiers(item.insertion_bone_ids, `肌肉止点骨骼列表（${item.muscle_id}）`);
    validateUniqueIdentifiers(item.spanned_joint_ids, `肌肉跨越关节列表（${item.muscle_id}）`);
    validateUniqueIdentifiers(item.evidence_relationship_ids, `肌肉解剖证据关系列表（${item.muscle_id}）`);
    if (item.topology_status === "structurally_connected" &&
        (item.origin_bone_ids.length === 0 || item.insertion_bone_ids.length === 0 ||
         item.spanned_joint_ids.length === 0 || item.evidence_relationship_ids.length === 0)) {
      throw new Error(`结构连通肌肉缺少起点、止点、跨关节或解剖证据：${item.muscle_id}`);
    }
    const graphItem = graphTopology.get(item.muscle_id);
    if (!graphItem || graphItem.topology_status !== item.topology_status ||
        JSON.stringify([...graphItem.origin_bone_ids].sort()) !== JSON.stringify([...item.origin_bone_ids].sort()) ||
        JSON.stringify([...graphItem.insertion_bone_ids].sort()) !== JSON.stringify([...item.insertion_bone_ids].sort()) ||
        JSON.stringify([...graphItem.spanned_joint_ids].sort()) !== JSON.stringify([...item.spanned_joint_ids].sort()) ||
        JSON.stringify([...graphItem.evidence_relationship_ids].sort()) !== JSON.stringify([...item.evidence_relationship_ids].sort())) {
      throw new Error(`肌肉拓扑与已审核解剖关系图不一致或证据无效：${item.muscle_id}`);
    }
    topologyByMuscle.set(item.muscle_id, item);
  }
  const forceByMuscle = new Map<string, HillMuscleForceResult>();
  for (const item of forces) {
    if (!item.muscle_id.trim() || forceByMuscle.has(item.muscle_id)) throw new Error(`肌肉力输入标识为空或重复：${item.muscle_id}`);
    if (item.force.model_status !== "sandbox_estimate") throw new Error(`肌肉力模型状态不受支持：${item.muscle_id}`);
    requireFiniteRange(item.force.tendon_force_newtons, 0, 200000, "肌腱方向肌力");
    forceByMuscle.set(item.muscle_id, item.force);
  }
  const armByMuscle = new Map<string, ReviewedMuscleMomentArm>();
  for (const arm of momentArms) {
    if (arm.joint_id !== jointId) continue;
    if (arm.review_status !== "reviewed" || !arm.muscle_id.trim() || !arm.reviewer.trim() ||
        !arm.source_url.trim() || !arm.source_title.trim() || !arm.source_license.trim() || !arm.source_evidence.trim() ||
        typeof arm.measurement_method !== "string" || !arm.measurement_method.trim() || typeof arm.population !== "string" || !arm.population.trim()) {
      throw new Error(`肌肉力臂缺少已审核状态或来源证据：${arm.muscle_id}`);
    }
    let sourceUrl: URL;
    try {
      sourceUrl = new URL(arm.source_url);
    } catch {
      throw new Error(`肌肉力臂来源地址无效：${arm.muscle_id}`);
    }
    if (sourceUrl.protocol !== "https:" && sourceUrl.protocol !== "http:") {
      throw new Error(`肌肉力臂来源必须使用 HTTP(S)：${arm.muscle_id}`);
    }
    requireFiniteRange(arm.signed_moment_arm_m, -0.5, 0.5, "有符号肌肉力臂");
    const condition = arm.measurement_condition;
    if (!condition || !Number.isFinite(condition.joint_angle_radians) ||
        !Number.isFinite(condition.musculotendon_length_m) || condition.musculotendon_length_m <= 0 ||
        !Number.isFinite(condition.joint_angle_tolerance_radians) || condition.joint_angle_tolerance_radians < 0 ||
        !Number.isFinite(condition.musculotendon_length_tolerance_m) || condition.musculotendon_length_tolerance_m < 0) {
      throw new Error(`肌肉力臂测量姿态或容差无效：${arm.muscle_id}`);
    }
    const measuredLength = pose.musculotendon_length_by_muscle_m[arm.muscle_id];
    if (!Number.isFinite(measuredLength) || measuredLength <= 0 ||
        Math.abs(pose.joint_angle_radians - condition.joint_angle_radians) > condition.joint_angle_tolerance_radians ||
        Math.abs(measuredLength - condition.musculotendon_length_m) > condition.musculotendon_length_tolerance_m) {
      throw new Error(`当前姿态超出已审核肌肉力臂的测量条件：${arm.muscle_id}`);
    }
    if (armByMuscle.has(arm.muscle_id)) throw new Error(`同一肌肉与关节存在重复力臂记录：${arm.muscle_id}`);
    armByMuscle.set(arm.muscle_id, arm);
  }

  const contributions: JointMuscleTorqueResult["contributions"] = [];
  for (const [muscleId, arm] of armByMuscle) {
    const muscle = topologyByMuscle.get(muscleId);
    if (!muscle || muscle.topology_status !== "structurally_connected" || !muscle.spanned_joint_ids.includes(jointId)) {
      throw new Error(`肌肉结构拓扑未确认跨越目标关节：${muscleId}`);
    }
    const force = forceByMuscle.get(muscleId);
    if (!force) throw new Error(`缺少肌肉力计算结果：${muscleId}`);
    const torque = force.tendon_force_newtons * arm.signed_moment_arm_m;
    if (!Number.isFinite(torque)) throw new Error(`肌肉力矩计算溢出：${muscleId}`);
    contributions.push({ muscle_id: muscleId, tendon_force_newtons: force.tendon_force_newtons,
      signed_moment_arm_m: arm.signed_moment_arm_m, torque_newton_meters: torque });
  }
  for (const muscleId of forceByMuscle.keys()) {
    if (!armByMuscle.has(muscleId)) throw new Error(`缺少已审核肌肉力臂：${muscleId}`);
  }
  contributions.sort((a, b) => a.muscle_id.localeCompare(b.muscle_id));
  const net = contributions.reduce((sum, item) => sum + item.torque_newton_meters, 0);
  const positive = contributions.reduce((sum, item) => sum + Math.max(0, item.torque_newton_meters), 0);
  const negative = contributions.reduce((sum, item) => sum + Math.min(0, item.torque_newton_meters), 0);
  if (![net, positive, negative].every(Number.isFinite)) throw new Error("关节肌肉力矩汇总发生数值溢出");
  return { joint_id: jointId, net_torque_newton_meters: net, positive_torque_newton_meters: positive,
    negative_torque_newton_meters: negative, contributions, model_status: "sandbox_estimate",
    assumptions: ["关节力矩按肌腱方向力乘以已审核的有符号力臂计算。",
      "力臂必须由外部来源提供，并绑定测量方法、人群、关节角度、肌肉长度及明确容差；不在测量条件内时拒绝套用。",
      "本函数不会在不同姿态之间插值或外推肌肉力臂。",
      "未包含关节被动结构、外载荷、惯性、阻尼、接触、肌腱动态和多体约束。",
      "结果仅用于沙盒研究，不得直接控制现实身体或医疗设备。"] };
}