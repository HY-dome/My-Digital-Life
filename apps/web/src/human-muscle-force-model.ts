export type HillMuscleParameters = {
  maximum_isometric_force_newtons: number;
  optimal_fiber_length_m: number;
  active_length_width: number;
  passive_slack_length_ratio: number;
  passive_stiffness: number;
  maximum_eccentric_force_ratio: number;
  eccentric_saturation_velocity_ratio: number;
  concentric_hill_shape: number;
  pennation_angle_radians: number;
  tendon_force_transmission: number;
};

export type HillMuscleState = {
  activation: number;
  normalized_fiber_length: number;
  normalized_shortening_velocity: number;
};

export type HillMuscleForceResult = {
  active_force_newtons: number;
  passive_force_newtons: number;
  fiber_force_newtons: number;
  tendon_force_newtons: number;
  active_length_factor: number;
  force_velocity_factor: number;
  pennation_projection: number;
  model_status: "sandbox_estimate";
  assumptions: string[];
};

function finiteInRange(value: number, min: number, max: number, label: string): void {
  if (!Number.isFinite(value) || value < min || value > max) throw new Error(`${label}必须在 ${min} 到 ${max} 之间`);
}

/**
 * Transparent, normalized Hill-type muscle approximation for sandbox research.
 * Positive shortening velocity means the fibers are shortening; negative means lengthening.
 * Parameters must come from an independently reviewed source or be explicitly labeled as hypothetical.
 * This is not a clinically validated or subject-calibrated physiological model.
 */
export function evaluateHillMuscleForce(parameters: HillMuscleParameters, state: HillMuscleState): HillMuscleForceResult {
  finiteInRange(parameters.maximum_isometric_force_newtons, 0.001, 100000, "最大等长肌力");
  finiteInRange(parameters.optimal_fiber_length_m, 0.001, 2, "最适肌纤维长度");
  finiteInRange(parameters.active_length_width, 0.05, 2, "主动长度曲线宽度");
  finiteInRange(parameters.passive_slack_length_ratio, 0.5, 2, "被动松弛长度比");
  finiteInRange(parameters.passive_stiffness, 0, 20, "被动刚度系数");
  finiteInRange(parameters.maximum_eccentric_force_ratio, 1, 2.5, "最大离心力比");
  finiteInRange(parameters.eccentric_saturation_velocity_ratio, 0.01, 5, "离心饱和速度比");
  finiteInRange(parameters.concentric_hill_shape, 0.01, 2, "向心 Hill 形状系数");
  finiteInRange(parameters.pennation_angle_radians, 0, Math.PI / 2, "羽状角");
  finiteInRange(parameters.tendon_force_transmission, 0, 1, "肌腱力传递系数");
  finiteInRange(state.activation, 0, 1, "神经激活比例");
  finiteInRange(state.normalized_fiber_length, 0.1, 3, "归一化肌纤维长度");
  finiteInRange(state.normalized_shortening_velocity, -5, 5, "归一化肌纤维缩短速度");

  const lengthOffset = (state.normalized_fiber_length - 1) / parameters.active_length_width;
  const activeLengthFactor = Math.exp(-(lengthOffset * lengthOffset));
  const velocity = state.normalized_shortening_velocity;
  const forceVelocityFactor = velocity >= 0
    ? (1 - velocity / 1.5) / (1 + velocity / parameters.concentric_hill_shape)
    : Math.min(parameters.maximum_eccentric_force_ratio,
        1 + (parameters.maximum_eccentric_force_ratio - 1) * Math.min(-velocity / parameters.eccentric_saturation_velocity_ratio, 1));
  const nonNegativeVelocityFactor = Math.max(0, forceVelocityFactor);
  const activeForce = parameters.maximum_isometric_force_newtons * state.activation * activeLengthFactor * nonNegativeVelocityFactor;
  const passiveExtension = Math.max(0, state.normalized_fiber_length - parameters.passive_slack_length_ratio);
  const passiveForce = parameters.maximum_isometric_force_newtons *
    (Math.exp(parameters.passive_stiffness * passiveExtension) - 1) /
    (Math.exp(parameters.passive_stiffness * Math.max(0, 3 - parameters.passive_slack_length_ratio)) - 1 || 1);
  const fiberForce = activeForce + passiveForce;
  const pennationProjection = Math.cos(parameters.pennation_angle_radians);
  const tendonForce = fiberForce * pennationProjection * parameters.tendon_force_transmission;

  return { active_force_newtons: activeForce, passive_force_newtons: passiveForce,
    fiber_force_newtons: fiberForce, tendon_force_newtons: tendonForce,
    active_length_factor: activeLengthFactor, force_velocity_factor: nonNegativeVelocityFactor,
    pennation_projection: pennationProjection, model_status: "sandbox_estimate",
    assumptions: ["采用归一化高斯主动长度—张力近似。", "采用简化 Hill 向心与饱和离心力—速度近似。",
      "被动张力采用归一化指数近似。", "未模拟肌腱独立弹性动力学、疲劳、温度、神经延迟及个体差异。",
      "输出不是临床测量值，参数未经个体校准时不得用于现实动作或医疗决策。"] };
}