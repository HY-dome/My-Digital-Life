export type MuscleActivationParameters = {
  activation_time_constant_seconds: number;
  deactivation_time_constant_seconds: number;
};

export type MuscleActivationState = {
  activation: number;
};

export type MuscleActivationStepResult = {
  previous_activation: number;
  neural_excitation: number;
  next_activation: number;
  time_constant_seconds: number;
  elapsed_seconds: number;
  model_status: "sandbox_estimate";
  assumptions: string[];
};

function finiteInRange(value: number, min: number, max: number, label: string): void {
  if (!Number.isFinite(value) || value < min || value > max) throw new Error(`${label}必须在 ${min} 到 ${max} 之间`);
}

/**
 * First-order excitation-to-activation dynamics with an exact exponential step.
 * This is a deliberately small control primitive for simulation, not a validated motor-unit model.
 */
export function stepMuscleActivation(
  parameters: MuscleActivationParameters,
  state: MuscleActivationState,
  neuralExcitation: number,
  elapsedSeconds: number
): MuscleActivationStepResult {
  finiteInRange(parameters.activation_time_constant_seconds, 0.001, 2, "肌肉激活时间常数");
  finiteInRange(parameters.deactivation_time_constant_seconds, 0.001, 2, "肌肉去激活时间常数");
  finiteInRange(state.activation, 0, 1, "当前肌肉激活状态");
  finiteInRange(neuralExcitation, 0, 1, "神经兴奋输入");
  finiteInRange(elapsedSeconds, 0.0001, 0.25, "模拟时间步长");

  const timeConstant = neuralExcitation > state.activation
    ? parameters.activation_time_constant_seconds
    : parameters.deactivation_time_constant_seconds;
  const decay = Math.exp(-elapsedSeconds / timeConstant);
  const nextActivation = neuralExcitation + (state.activation - neuralExcitation) * decay;
  const boundedActivation = Math.min(1, Math.max(0, nextActivation));

  return { previous_activation: state.activation, neural_excitation: neuralExcitation,
    next_activation: boundedActivation, time_constant_seconds: timeConstant,
    elapsed_seconds: elapsedSeconds, model_status: "sandbox_estimate",
    assumptions: ["采用单状态一阶指数激活/去激活动力学。",
      "激活与去激活使用独立时间常数，但不模拟运动单位招募、放电率编码或神经传导延迟。",
      "不包含肌肉疲劳、协同肌调节、感觉反馈或个体参数校准。",
      "输出仅用于沙盒仿真，不可用于真实人体或医疗设备控制。"] };
}