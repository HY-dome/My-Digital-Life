export type ReviewedMuscleActuator = {
  muscle_id: string;
  maximum_tendon_force_newtons: number;
  current_excitation: number;
  effort_weight: number;
  moment_arms: Array<{
    joint_id: string;
    signed_moment_arm_m: number;
    review_status: "reviewed";
    source_url: string;
    source_title: string;
    source_license: string;
    source_evidence: string;
    reviewer: string;
  }>;
};

export type DesiredJointTorque = { joint_id: string; torque_newton_meters: number; weight?: number };
export type MuscleCoordinationOptions = { regularization?: number; iterations?: number };
export type MuscleCoordinationResult = {
  excitation_targets: Array<{ muscle_id: string; excitation: number; estimated_torque_by_joint: Array<{ joint_id: string; torque_newton_meters: number }> }>;
  joint_residuals: Array<{ joint_id: string; desired_torque_newton_meters: number; estimated_torque_newton_meters: number; residual_newton_meters: number }>;
  objective_value: number;
  iterations: number;
  model_status: "sandbox_estimate";
  assumptions: string[];
};

function finiteRange(value: number, min: number, max: number, label: string): void {
  if (!Number.isFinite(value) || value < min || value > max) throw new Error(`${label}必须在 ${min} 到 ${max} 之间`);
}

/**
 * Bounded multi-joint muscle excitation allocator.
 * Uses projected gradient descent to minimize weighted torque error plus excitation regularization.
 * Moment arms must be explicitly reviewed and sourced; no anatomical inference is performed.
 */
export function allocateMuscleExcitation(
  actuators: ReviewedMuscleActuator[],
  desiredTorques: DesiredJointTorque[],
  options: MuscleCoordinationOptions = {}
): MuscleCoordinationResult {
  if (actuators.length === 0 || desiredTorques.length === 0) throw new Error("肌肉执行器和目标关节力矩不能为空");
  const regularization = options.regularization ?? 0.02;
  const iterations = options.iterations ?? 500;
  finiteRange(regularization, 0.000001, 100, "激活正则化系数");
  finiteRange(iterations, 1, 5000, "优化迭代次数");
  if (!Number.isInteger(iterations)) throw new Error("优化迭代次数必须为整数");

  const jointIds = desiredTorques.map((item) => item.joint_id);
  if (jointIds.some((id) => !id.trim()) || new Set(jointIds).size !== jointIds.length) throw new Error("目标关节标识不能为空或重复");
  const desired = desiredTorques.map((item) => {
    finiteRange(item.torque_newton_meters, -10000, 10000, "目标关节力矩");
    const weight = item.weight ?? 1;
    finiteRange(weight, 0.0001, 1000, "关节目标权重");
    return { ...item, weight };
  });
  const muscleIds = actuators.map((item) => item.muscle_id);
  if (muscleIds.some((id) => !id.trim()) || new Set(muscleIds).size !== muscleIds.length) throw new Error("肌肉标识不能为空或重复");

  const matrix = desired.map((joint) => actuators.map((muscle) => {
    finiteRange(muscle.maximum_tendon_force_newtons, 0.001, 200000, "肌肉最大肌腱力");
    finiteRange(muscle.current_excitation, 0, 1, "当前神经兴奋");
    finiteRange(muscle.effort_weight, 0.0001, 1000, "肌肉努力权重");
    const matching = muscle.moment_arms.filter((arm) => arm.joint_id === joint.joint_id);
    if (matching.length !== 1) throw new Error(`肌肉 ${muscle.muscle_id} 对关节 ${joint.joint_id} 必须恰有一条审核力臂记录`);
    const arm = matching[0];
    if (arm.review_status !== "reviewed" || !arm.reviewer.trim() || !arm.source_url.trim() ||
        !arm.source_title.trim() || !arm.source_license.trim() || !arm.source_evidence.trim()) {
      throw new Error(`肌肉 ${muscle.muscle_id} 的力臂缺少审核或来源证据`);
    }
    finiteRange(arm.signed_moment_arm_m, -0.5, 0.5, "有符号肌肉力臂");
    return muscle.maximum_tendon_force_newtons * arm.signed_moment_arm_m;
  }));

  const n = actuators.length;
  const m = desired.length;
  const weights = desired.map((item) => item.weight);
  const effort = actuators.map((item) => item.effort_weight);
  const baseline = actuators.map((item) => item.current_excitation);
  let excitation = [...baseline];
  let lipschitz = regularization;
  for (let i = 0; i < m; i += 1) {
    let rowNorm = 0;
    for (let k = 0; k < n; k += 1) rowNorm += weights[i] * matrix[i][k] * matrix[i][k];
    lipschitz += rowNorm;
  }
  for (let k = 0; k < n; k += 1) lipschitz += regularization * effort[k];
  const step = 1 / Math.max(lipschitz, 0.000001);

  for (let iteration = 0; iteration < iterations; iteration += 1) {
    const predicted = matrix.map((row) => row.reduce((sum, coefficient, k) => sum + coefficient * excitation[k], 0));
    const gradient = actuators.map((_, k) => {
      let value = regularization * effort[k] * (excitation[k] - baseline[k]);
      for (let i = 0; i < m; i += 1) value += weights[i] * matrix[i][k] * (predicted[i] - desired[i].torque_newton_meters);
      return value;
    });
    excitation = excitation.map((value, k) => Math.min(1, Math.max(0, value - step * gradient[k])));
  }

  const predicted = matrix.map((row) => row.reduce((sum, coefficient, k) => sum + coefficient * excitation[k], 0));
  const residuals = desired.map((item, i) => ({ joint_id: item.joint_id, desired_torque_newton_meters: item.torque_newton_meters,
    estimated_torque_newton_meters: predicted[i], residual_newton_meters: item.torque_newton_meters - predicted[i] }));
  let objective = 0;
  for (let i = 0; i < m; i += 1) objective += 0.5 * weights[i] * residuals[i].residual_newton_meters ** 2;
  for (let k = 0; k < n; k += 1) objective += 0.5 * regularization * effort[k] * (excitation[k] - baseline[k]) ** 2;

  return { excitation_targets: actuators.map((muscle, k) => ({ muscle_id: muscle.muscle_id, excitation: excitation[k],
    estimated_torque_by_joint: desired.map((joint, i) => ({ joint_id: joint.joint_id, torque_newton_meters: matrix[i][k] * excitation[k] })) })),
    joint_residuals: residuals, objective_value: objective, iterations, model_status: "sandbox_estimate",
    assumptions: ["使用有界投影梯度下降分配多关节肌肉神经兴奋目标。",
      "每块肌肉的力矩能力以最大肌腱力乘已审核有符号力臂近似，未纳入力—长度—速度动态的完整耦合。",
      "目标是加权力矩误差与相对当前兴奋状态变化的正则化折中，不保证所有目标均可达。",
      "不包含运动学约束、肌肉疲劳、神经控制延迟、关节接触、稳定性约束或人体个体校准。",
      "结果仅为沙盒控制目标，不可用于真实人体、外骨骼或医疗设备。"] };
}