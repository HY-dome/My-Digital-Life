export type HumanJointDynamicsParameters = {
  moment_of_inertia_kg_m2: number;
  rotational_damping_newton_meter_seconds_per_radian: number;
  minimum_angle_radians: number;
  maximum_angle_radians: number;
};

export type HumanJointDynamicsState = { angle_radians: number; angular_velocity_radians_per_second: number };
export type HumanJointDynamicsInput = {
  muscle_torque_newton_meters: number;
  external_torque_newton_meters?: number;
  gravity_torque_newton_meters?: number;
  elapsed_seconds: number;
};
export type HumanJointDynamicsResult = {
  previous_state: HumanJointDynamicsState;
  next_state: HumanJointDynamicsState;
  applied_torque_newton_meters: number;
  damping_torque_newton_meters: number;
  net_torque_newton_meters: number;
  angular_acceleration_radians_per_second_squared: number;
  constraint_applied: "none" | "minimum_angle" | "maximum_angle";
  model_status: "sandbox_estimate";
  assumptions: string[];
};

function finiteRange(value: number, min: number, max: number, label: string): void {
  if (!Number.isFinite(value) || value < min || value > max) throw new Error(`${label}必须在 ${min} 到 ${max} 之间`);
}

/**
 * Single-DOF rotational joint dynamics using semi-implicit Euler integration.
 * Gravity and external torques are supplied by the caller; this module does not infer anatomy or loads.
 * This is a bounded sandbox primitive, not a validated whole-body multibody solver.
 */
export function stepHumanJointDynamics(
  parameters: HumanJointDynamicsParameters,
  state: HumanJointDynamicsState,
  input: HumanJointDynamicsInput
): HumanJointDynamicsResult {
  finiteRange(parameters.moment_of_inertia_kg_m2, 0.00001, 1000, "关节等效转动惯量");
  finiteRange(parameters.rotational_damping_newton_meter_seconds_per_radian, 0, 10000, "关节旋转阻尼");
  finiteRange(parameters.minimum_angle_radians, -Math.PI * 4, Math.PI * 4, "关节最小角度");
  finiteRange(parameters.maximum_angle_radians, -Math.PI * 4, Math.PI * 4, "关节最大角度");
  if (parameters.minimum_angle_radians >= parameters.maximum_angle_radians) throw new Error("关节最小角度必须小于最大角度");
  finiteRange(state.angle_radians, -Math.PI * 4, Math.PI * 4, "当前关节角度");
  finiteRange(state.angular_velocity_radians_per_second, -100, 100, "当前关节角速度");
  finiteRange(input.muscle_torque_newton_meters, -10000, 10000, "肌肉合力矩");
  const external = input.external_torque_newton_meters ?? 0;
  const gravity = input.gravity_torque_newton_meters ?? 0;
  finiteRange(external, -10000, 10000, "外部力矩");
  finiteRange(gravity, -10000, 10000, "重力力矩");
  finiteRange(input.elapsed_seconds, 0.0001, 0.05, "模拟时间步长");
  if (state.angle_radians < parameters.minimum_angle_radians || state.angle_radians > parameters.maximum_angle_radians) {
    throw new Error("当前关节角度已超出配置约束范围");
  }

  const dampingTorque = -parameters.rotational_damping_newton_meter_seconds_per_radian * state.angular_velocity_radians_per_second;
  const appliedTorque = input.muscle_torque_newton_meters + external + gravity;
  const netTorque = appliedTorque + dampingTorque;
  const angularAcceleration = netTorque / parameters.moment_of_inertia_kg_m2;
  const nextVelocityRaw = state.angular_velocity_radians_per_second + angularAcceleration * input.elapsed_seconds;
  // Keep emitted state inside the same admissible range enforced on the next integration step.
  finiteRange(nextVelocityRaw, -100, 100, "预测关节角速度");
  const nextAngleRaw = state.angle_radians + nextVelocityRaw * input.elapsed_seconds;
  let nextAngle = nextAngleRaw;
  let nextVelocity = nextVelocityRaw;
  let constraint: HumanJointDynamicsResult["constraint_applied"] = "none";
  if (nextAngleRaw < parameters.minimum_angle_radians) {
    nextAngle = parameters.minimum_angle_radians;
    nextVelocity = Math.max(0, nextVelocityRaw);
    constraint = "minimum_angle";
  } else if (nextAngleRaw > parameters.maximum_angle_radians) {
    nextAngle = parameters.maximum_angle_radians;
    nextVelocity = Math.min(0, nextVelocityRaw);
    constraint = "maximum_angle";
  }

  return { previous_state: { ...state }, next_state: { angle_radians: nextAngle, angular_velocity_radians_per_second: nextVelocity },
    applied_torque_newton_meters: appliedTorque, damping_torque_newton_meters: dampingTorque,
    net_torque_newton_meters: netTorque, angular_acceleration_radians_per_second_squared: angularAcceleration,
    constraint_applied: constraint, model_status: "sandbox_estimate",
    assumptions: ["使用单自由度转动方程：I·角加速度 = 肌肉力矩 + 外力矩 + 重力力矩 + 阻尼力矩。",
      "使用半隐式 Euler 步进；输入力矩在单个时间步内视为常量。",
      "转动惯量、阻尼、重力力矩和外载荷由调用方提供，本模块不从人体几何自动推断。",
      "关节角度限位采用非弹性硬约束，不模拟软组织接触、关节面接触、韧带或软骨。",
      "仅为沙盒单关节近似，不包含全身多体耦合、碰撞、摩擦、肌腱弹性或人体个体校准。"] };
}