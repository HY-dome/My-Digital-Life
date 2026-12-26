import type { JointMuscleTorqueResult } from "./human-joint-muscle-torque";
import { stepHumanJointDynamics, type HumanJointDynamicsInput, type HumanJointDynamicsParameters, type HumanJointDynamicsState } from "./human-joint-dynamics";

export function advanceJointFromMuscleTorque(
  muscleTorque: JointMuscleTorqueResult,
  parameters: HumanJointDynamicsParameters,
  state: HumanJointDynamicsState,
  input: Omit<HumanJointDynamicsInput, "muscle_torque_newton_meters">
) {
  if (muscleTorque.model_status !== "sandbox_estimate") throw new Error("不支持的肌肉力矩模型状态");
  if (!Number.isFinite(muscleTorque.net_torque_newton_meters)) throw new Error("肌肉净力矩必须为有限数值");
  const dynamics = stepHumanJointDynamics(parameters, state, {
    ...input, muscle_torque_newton_meters: muscleTorque.net_torque_newton_meters
  });
  return { joint_id: muscleTorque.joint_id, muscle_torque_newton_meters: muscleTorque.net_torque_newton_meters,
    dynamics, model_status: "sandbox_estimate" as const,
    assumptions: ["肌肉净力矩直接作为单自由度关节动力学的肌肉输入力矩。",
      "重力力矩和外部力矩仍需由调用方提供，不会自动推断。",
      "该接口未实现全身多关节耦合与接触求解。"] };
}