import type { MuscleCoordinationResult } from "./human-muscle-coordination";
import { advanceCoordinatedMuscleActivations, type MuscleActivationRuntimeState } from "./human-muscle-control-step";
import { evaluateHillMuscleForce, type HillMuscleForceResult, type HillMuscleParameters, type HillMuscleState } from "./human-muscle-force-model";
import { evaluateReviewedJointMuscleTorque, type ReviewedMuscleMomentArm, type JointMusclePoseCondition, type JointMuscleTorqueResult, type JointMuscleForceInput } from "./human-joint-muscle-torque";
import type { HumanMuscleStructuralTopology } from "./human-muscle-topology";
import type { HumanAnatomyGraph } from "./human-anatomy-graph";
import { solveSeriesElasticMuscle, type SeriesElasticMuscleParameters } from "./human-muscle-tendon-series-elastic";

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
  anatomy_graph:HumanAnatomyGraph;
  reviewed_moment_arms:ReviewedMuscleMomentArm[];
  joint_ids:string[];
  joint_pose_conditions:Array<{joint_id:string;pose:JointMusclePoseCondition}>;
  elapsed_seconds:number;
  series_elastic_geometry?:Array<{muscle_id:string;musculotendon_length_m:number;previous_fiber_length_m:number;tendon_slack_length_m:number;tendon_strain_at_max_isometric_force:number;tendon_curve_shape:number}>;
};

/** Connects excitation allocation, activation dynamics, Hill force, reviewed topology/moment arms, and joint torque synthesis. */
export function stepHumanMuscleSystem(input:HumanMuscleSystemStepInput) {
  if(input.joint_ids.length===0||input.joint_ids.some(id=>!id.trim())||new Set(input.joint_ids).size!==input.joint_ids.length) throw new Error("目标关节标识不能为空或重复");
  const targetIds=input.coordination.excitation_targets.map(target=>target.muscle_id);
  const modelIds=input.muscle_models.map(model=>model.muscle_id);
  if(targetIds.some(id=>!id.trim())||new Set(targetIds).size!==targetIds.length) throw new Error("肌肉协同目标标识不能为空或重复");
  if(modelIds.some(id=>!id.trim())||new Set(modelIds).size!==modelIds.length) throw new Error("肌肉模型标识不能为空或重复");
  if(targetIds.length!==modelIds.length||targetIds.some(id=>!modelIds.includes(id))) throw new Error("肌肉模型集合必须与协同兴奋目标完全一致");
  const poseByJoint=new Map(input.joint_pose_conditions.map(item=>[item.joint_id,item.pose]));
  if(poseByJoint.size!==input.joint_pose_conditions.length||input.joint_ids.some(id=>!poseByJoint.has(id))||input.joint_pose_conditions.some(item=>!input.joint_ids.includes(item.joint_id))) throw new Error("每个目标关节必须且只能提供一份姿态条件");
  const activationSteps=advanceCoordinatedMuscleActivations(input.coordination,input.activation_states,input.elapsed_seconds);
  const activationById=new Map(activationSteps.map(step=>[step.muscle_id,step.next_activation]));
  const seriesGeometry=input.series_elastic_geometry??[];
  const seriesById=new Map(seriesGeometry.map(item=>[item.muscle_id,item]));
  if(seriesById.size!==seriesGeometry.length||seriesGeometry.some(item=>!item.muscle_id.trim())) throw new Error("肌腱几何输入标识不能为空或重复");
  if(seriesGeometry.length>0&&(seriesGeometry.length!==modelIds.length||modelIds.some(id=>!seriesById.has(id)))) throw new Error("启用串联弹性模型时必须为每块肌肉提供完整几何输入");
  const seriesElasticSolutions=new Map<string,ReturnType<typeof solveSeriesElasticMuscle>>();
  const muscleForces:JointMuscleForceInput[] = input.muscle_models.map(model=>{
    const activation=activationById.get(model.muscle_id);
    if(activation===undefined) throw new Error(`缺少肌肉激活状态：${model.muscle_id}`);
    const geometry=seriesById.get(model.muscle_id);
    let force:HillMuscleForceResult;
    if(geometry){
      const parameters:SeriesElasticMuscleParameters={...model.parameters,tendon_slack_length_m:geometry.tendon_slack_length_m,tendon_strain_at_max_isometric_force:geometry.tendon_strain_at_max_isometric_force,tendon_curve_shape:geometry.tendon_curve_shape};
      const solution=solveSeriesElasticMuscle({parameters,musculotendon_length_m:geometry.musculotendon_length_m,activation,previous_fiber_length_m:geometry.previous_fiber_length_m,elapsed_seconds:input.elapsed_seconds});
      seriesElasticSolutions.set(model.muscle_id,solution);
      force=evaluateHillMuscleForce(model.parameters,{activation,normalized_fiber_length:solution.normalized_fiber_length,normalized_shortening_velocity:solution.normalized_shortening_velocity});
    }else force=evaluateHillMuscleForce(model.parameters,{...model.state,activation});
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
    return evaluateReviewedJointMuscleTorque(jointId,participatingTopology,participatingForces,participatingArms,input.anatomy_graph,poseByJoint.get(jointId)!);
  });
  return {activation_steps:activationSteps,muscle_forces:muscleForces,series_elastic_solutions:[...seriesElasticSolutions.entries()].map(([muscle_id,solution])=>({muscle_id,...solution})),joint_torques:jointTorques,
    model_status:"sandbox_estimate" as const,
    assumptions:["本步将协同兴奋分配、肌肉激活时间响应、Hill 型肌腱方向力和已审核关节力臂力矩合成为一条沙盒计算链。",
      "未提供串联弹性几何时，归一化纤维长度与缩短速度由调用方提供；提供完整几何时，本步求解肌腱与肌纤维串联力平衡并将纤维状态反馈给Hill模型。",
      "仅对明确结构连通且具有已审核力臂证据的肌肉汇总关节力矩；不推断缺失解剖关系。",
      "该步骤不执行关节动力学积分、接触求解、全身稳定控制或神经感觉反馈。",
      "所有结果均为沙盒估计，不可用于真实人体、外骨骼或医疗设备控制。"]};
}