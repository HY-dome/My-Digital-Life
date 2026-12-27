import type { MuscleActivationParameters } from "./human-muscle-activation";
import { stepMuscleActivation } from "./human-muscle-activation";
import type { MuscleCoordinationResult } from "./human-muscle-coordination";

export type MuscleActivationRuntimeState = { muscle_id: string; activation: number; parameters: MuscleActivationParameters };
export type CoordinatedActivationStep = {
  muscle_id: string;
  neural_excitation_target: number;
  previous_activation: number;
  next_activation: number;
  model_status: "sandbox_estimate";
};

/** Applies coordinated neural excitation targets to per-muscle activation states for one bounded simulation step. */
export function advanceCoordinatedMuscleActivations(
  coordination: MuscleCoordinationResult,
  states: MuscleActivationRuntimeState[],
  elapsedSeconds: number
): CoordinatedActivationStep[] {
  if (coordination.model_status !== "sandbox_estimate") throw new Error("不支持的肌肉协同模型状态");
  if (!Number.isFinite(elapsedSeconds) || elapsedSeconds < 0.0001 || elapsedSeconds > 0.25) throw new Error("模拟时间步长必须在 0.0001 到 0.25 之间");
  const targetIds = coordination.excitation_targets.map((target) => target.muscle_id);
  if (targetIds.some((id) => !id.trim()) || new Set(targetIds).size !== targetIds.length) throw new Error("肌肉协同目标标识不能为空或重复");
  for (const target of coordination.excitation_targets) {
    if (!Number.isFinite(target.excitation) || target.excitation < 0 || target.excitation > 1) throw new Error(`肌肉神经兴奋目标必须在0到1之间：${target.muscle_id}`);
    const jointIds = target.estimated_torque_by_joint.map((item) => item.joint_id);
    if (jointIds.some((id) => !id.trim()) || new Set(jointIds).size !== jointIds.length || target.estimated_torque_by_joint.some((item) => !Number.isFinite(item.torque_newton_meters))) throw new Error(`肌肉关节力矩估计无效：${target.muscle_id}`);
  }
  const stateById = new Map(states.map((state) => [state.muscle_id, state]));
  if (stateById.size !== states.length || states.some((state) => !state.muscle_id.trim())) throw new Error("肌肉激活状态标识不能为空或重复");
  if (stateById.size !== coordination.excitation_targets.length) throw new Error("肌肉协同目标与激活状态数量不一致");
  return coordination.excitation_targets.map((target) => {
    const state = stateById.get(target.muscle_id);
    if (!state) throw new Error(`缺少肌肉激活运行状态：${target.muscle_id}`);
    const step = stepMuscleActivation(state.parameters, { activation: state.activation }, target.excitation, elapsedSeconds);
    return { muscle_id: target.muscle_id, neural_excitation_target: target.excitation,
      previous_activation: step.previous_activation, next_activation: step.next_activation, model_status: "sandbox_estimate" };
  });
}