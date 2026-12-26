import type { MuscleCoordinationResult } from "./human-muscle-coordination";
import { advanceCoordinatedMuscleActivations, type MuscleActivationRuntimeState } from "./human-muscle-control-step";
import { evaluateHillMuscleForce, type HillMuscleForceResult, type HillMuscleParameters, type HillMuscleState } from "./human-muscle-force-model";
import { evaluateReviewedJointMuscleTorque, type ReviewedMuscleMomentArm, type JointMuscleTorqueResult, type JointMuscleForceInput } from "./human-joint-muscle-torque";
import type { HumanMuscleStructuralTopology } from "./human-muscle-topology";

export type MuscleSystemModel = {
  muscle_id:string;
  parameters:HillMuscleParameters;
  state:Omit<HillMuscleState,"activation">;
};

export type HumanMuscleSystemStepInput = {
  coordination:MuscleCoordinationResult;
  activation_states:MuscleActivationRuntimeState[];
  muscle_models:MuscleSystemModel[];
  topology:HumanMuscleStructuralTopology[];
  reviewed_moment_arms:ReviewedMuscleMomentArm[];
  joint_ids:string[];
  elapsed_seconds:number;
};

/** Connects excitation allocation, activation dynamics, Hill force, reviewed topology/moment arms, and joint torque synthesis. */
export function stepHumanMuscleSystem(input:HumanMuscleSystemStepInput) {
  if(input.joint_ids.length===0||input.joint_ids.some(id=>!id.trim())||new Set(input.joint_ids).size!==input.joint_ids.length) throw new Error("目标关节标识不能为空或重复");
  const targetIds=input.coordination.excitation_targets.map(target=>target.muscle_id);
  const modelIds=input.muscle_models.map(model=>model.muscle_id);
  if(targetIds.some(id=>!id.trim())||new Set(targetIds).size!==targetIds.length) throw new Error("肌肉协同目标标识不能为空或重复");
  if(modelIds.some(id=>!id.trim())||new Set(modelIds).size!==modelIds.length) throw new Error("肌肉模型标识不能为空或重复");
  if(targetIds.length!==modelIds.length||targetIds.some(id=>!modelIds.includes(id))) throw new Error("肌肉模型集合必须与协同兴奋目标完全一致");
  const activationSteps=advanceCoordinatedMuscleActivations(input.coordination,input.activation_states,input.elapsed_seconds);
  const activationById=new Map(activationSteps.map(step=>[step.muscle_id,step.next_activation]));
  const muscleForces:JointMuscleForceInput[] = input.muscle_models.map(model=>{
    const activation=activationById.get(model.muscle_id);
    if(activation===undefined) throw new Error(`缺少肌肉激活状态：${model.muscle_id}`);
    const force:HillMuscleForceResult=evaluateHillMuscleForce(model.parameters,{...model.state,activation});
    return {muscle_id:model.muscle_id,force};
  });
  const topologyById=new Map(input.topology.map(item=>[item.muscle_id,item]));
  if(topologyById.size!==input.topology.length) throw new Error("肌肉结构拓扑标识不能为空或重复");
  const jointTorques:JointMuscleTorqueResult[]=input.joint_ids.map(jointId=>{
    const participatingIds=new Set(input.topology.filter(item=>item.topology_status==="structurally_connected"&&item.spanned_joint_ids.includes(jointId)).map(item=>item.muscle_id));
    const participatingTopology=input.topology.filter(item=>participatingIds.has(item.muscle_id));
    const participatingForces=muscleForces.filter(item=>participatingIds.has(item.muscle_id));
    const participatingArms=input.reviewed_moment_arms.filter(arm=>arm.joint_id===jointId&&participatingIds.has(arm.muscle_id));
    if(participatingIds.size===0) throw new Error(`目标关节没有已审核且结构连通的肌肉：${jointId}`);
    return evaluateReviewedJointMuscleTorque(jointId,participatingTopology,participatingForces,participatingArms);
  });
  return {activation_steps:activationSteps,muscle_forces:muscleForces,joint_torques:jointTorques,
    model_status:"sandbox_estimate" as const,
    assumptions:["本步将协同兴奋分配、肌肉激活时间响应、Hill 型肌腱方向力和已审核关节力臂力矩合成为一条沙盒计算链。",
      "肌肉模型的归一化纤维长度与缩短速度由调用方提供，本步不求解肌腱-肌纤维串联弹性兼容。",
      "仅对明确结构连通且具有已审核力臂证据的肌肉汇总关节力矩；不推断缺失解剖关系。",
      "该步骤不执行关节动力学积分、接触求解、全身稳定控制或神经感觉反馈。",
      "所有结果均为沙盒估计，不可用于真实人体、外骨骼或医疗设备控制。"]};
}