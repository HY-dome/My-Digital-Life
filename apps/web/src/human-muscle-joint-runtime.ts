import { stepHumanMuscleSystem, type HumanMuscleSystemStepInput } from "./human-muscle-system-step";
import { stepHumanJointDynamics, type HumanJointDynamicsParameters, type HumanJointDynamicsState, type HumanJointDynamicsResult } from "./human-joint-dynamics";

export type MuscleDrivenJointRuntimeInput = HumanMuscleSystemStepInput & {
  joint_runtime: Array<{joint_id:string;parameters:HumanJointDynamicsParameters;state:HumanJointDynamicsState;external_torque_newton_meters?:number;gravity_torque_newton_meters?:number}>;
};

/** Advances the muscle system and feeds its net torque into each matching single-DOF joint sandbox integrator. */
export function stepMuscleDrivenJointRuntime(input:MuscleDrivenJointRuntimeInput) {
  const jointIds=input.joint_ids;
  const runtimeIds=input.joint_runtime.map(item=>item.joint_id);
  if(runtimeIds.some(id=>!id.trim())||new Set(runtimeIds).size!==runtimeIds.length) throw new Error("关节运行时标识不能为空或重复");
  if(runtimeIds.length!==jointIds.length||jointIds.some(id=>!runtimeIds.includes(id))) throw new Error("关节运行时集合必须与肌肉系统目标关节完全一致");
  const muscle=stepHumanMuscleSystem(input);
  const torqueByJoint=new Map(muscle.joint_torques.map(item=>[item.joint_id,item.net_torque_newton_meters]));
  const jointSteps: Array<{joint_id:string;muscle_torque_newton_meters:number;dynamics:HumanJointDynamicsResult}>=input.joint_runtime.map(runtime=>{
    const muscleTorque=torqueByJoint.get(runtime.joint_id);
    if(muscleTorque===undefined) throw new Error(`缺少关节肌肉净力矩：${runtime.joint_id}`);
    return {joint_id:runtime.joint_id,muscle_torque_newton_meters:muscleTorque,
      dynamics:stepHumanJointDynamics(runtime.parameters,runtime.state,{muscle_torque_newton_meters:muscleTorque,
        external_torque_newton_meters:runtime.external_torque_newton_meters,
        gravity_torque_newton_meters:runtime.gravity_torque_newton_meters,elapsed_seconds:input.elapsed_seconds})};
  });
  return {muscle_system:muscle,joint_steps:jointSteps,model_status:"sandbox_estimate" as const,
    assumptions:["本步将肌肉协同、激活动力学、Hill肌力与已审核力臂净力矩接入单自由度关节半隐式Euler积分。",
      "每个目标关节必须提供独立的等效转动惯量、阻尼、角度约束和当前状态；外力矩与重力力矩由调用方提供。",
      "当前不是全身多体求解器，不包含关节间惯性耦合、约束冲量、接触、韧带/软骨或自动重力几何推断。",
      "模型和参数未经人体个体校准，仅用于数值沙盒，不得驱动现实人体或医疗设备。"]};
}