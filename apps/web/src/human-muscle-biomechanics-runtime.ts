import { evaluateMuscleKinematics, type ArticulatedSegmentDefinition, type MuscleAttachmentDefinition, type MuscleKinematicsPreviousState } from "./human-muscle-kinematics";
import { stepMuscleDrivenJointRuntime, type MuscleDrivenJointRuntimeInput } from "./human-muscle-joint-runtime";
import type { HumanMuscleSystemStepInput } from "./human-muscle-system-step";

type BaseMuscleInput=Omit<HumanMuscleSystemStepInput,"series_elastic_geometry">;
type JointRuntime=MuscleDrivenJointRuntimeInput["joint_runtime"];
export type HumanMuscleBiomechanicsRuntimeInput=BaseMuscleInput & {
  segments:ArticulatedSegmentDefinition[];
  attachments:MuscleAttachmentDefinition[];
  previous_muscle_kinematics:MuscleKinematicsPreviousState[];
  previous_fiber_lengths:Array<{muscle_id:string;fiber_length_m:number}>;
  tendon_parameters:Array<{muscle_id:string;tendon_slack_length_m:number;tendon_strain_at_max_isometric_force:number;tendon_curve_shape:number}>;
  joint_runtime:JointRuntime;
  joint_angle_bindings:Array<{joint_id:string;segment_id:string}>;
};

/** One sandbox step from articulated pose -> muscle geometry -> series elasticity -> muscle torque -> joint integration. */
export function stepHumanMuscleBiomechanics(input:HumanMuscleBiomechanicsRuntimeInput){
  const muscleIds=input.muscle_models.map(item=>item.muscle_id);
  const exactMuscleSet=(ids:string[],label:string)=>{if(ids.length!==muscleIds.length||new Set(ids).size!==ids.length||muscleIds.some(id=>!ids.includes(id)))throw new Error(`${label}必须与肌肉模型集合完全一致且标识唯一`);};
  exactMuscleSet(input.attachments.map(item=>item.muscle_id),"肌肉附着集合");
  exactMuscleSet(input.previous_fiber_lengths.map(item=>item.muscle_id),"上一帧肌纤维长度集合");
  exactMuscleSet(input.tendon_parameters.map(item=>item.muscle_id),"肌腱参数集合");
  if(input.previous_fiber_lengths.some(item=>!Number.isFinite(item.fiber_length_m)||item.fiber_length_m<=0))throw new Error("上一帧肌纤维长度必须为有限正数");
  const bindingIds=input.joint_angle_bindings.map(item=>item.joint_id),segmentIds=input.joint_angle_bindings.map(item=>item.segment_id);
  const runtimeIds=input.joint_runtime.map(item=>item.joint_id);
  if(bindingIds.length!==runtimeIds.length||new Set(bindingIds).size!==bindingIds.length||runtimeIds.some(id=>!bindingIds.includes(id)))throw new Error("关节角度绑定必须与关节运行时集合完全一致且唯一");
  if(new Set(segmentIds).size!==segmentIds.length)throw new Error("一个骨骼段不能绑定多个关节运行时");
  for(const binding of input.joint_angle_bindings){const segment=input.segments.find(item=>item.segment_id===binding.segment_id);if(!segment||segment.parent_segment_id===null||!Number.isFinite(segment.joint_angle_radians))throw new Error(`关节角度绑定指向无效子骨骼段：${binding.segment_id}`);}
  const kinematics=evaluateMuscleKinematics(input.segments,input.attachments,input.previous_muscle_kinematics,input.elapsed_seconds);
  const geometryById=new Map(kinematics.muscles.map(item=>[item.muscle_id,item]));
  const fiberById=new Map(input.previous_fiber_lengths.map(item=>[item.muscle_id,item.fiber_length_m]));
  const tendonById=new Map(input.tendon_parameters.map(item=>[item.muscle_id,item]));
  const series_elastic_geometry=muscleIds.map(muscle_id=>{const geometry=geometryById.get(muscle_id),fiberLength=fiberById.get(muscle_id),tendon=tendonById.get(muscle_id);if(!geometry||fiberLength===undefined||!tendon)throw new Error(`肌肉串联弹性输入不完整：${muscle_id}`);return {muscle_id,musculotendon_length_m:geometry.musculotendon_length_m,previous_fiber_length_m:fiberLength,tendon_slack_length_m:tendon.tendon_slack_length_m,tendon_strain_at_max_isometric_force:tendon.tendon_strain_at_max_isometric_force,tendon_curve_shape:tendon.tendon_curve_shape};});
  const runtimeInput:MuscleDrivenJointRuntimeInput={...input,series_elastic_geometry};
  const dynamics=stepMuscleDrivenJointRuntime(runtimeInput);
  const nextAngleByJoint=new Map(dynamics.joint_steps.map(item=>[item.joint_id,item.dynamics.next_state.angle_radians]));
  const next_segments=input.segments.map(segment=>{const binding=input.joint_angle_bindings.find(item=>item.segment_id===segment.segment_id);return binding?{...segment,joint_angle_radians:nextAngleByJoint.get(binding.joint_id)!}:segment;});
  const next_fiber_lengths=dynamics.muscle_system.series_elastic_solutions.map(item=>({muscle_id:item.muscle_id,fiber_length_m:item.fiber_length_m}));
  const next_muscle_kinematics=kinematics.muscles.map(item=>({muscle_id:item.muscle_id,musculotendon_length_m:item.musculotendon_length_m}));
  const activationById=new Map(dynamics.muscle_system.activation_steps.map(item=>[item.muscle_id,item.next_activation]));
  const next_activation_states=input.activation_states.map(state=>({...state,activation:activationById.get(state.muscle_id)!}));
  return {kinematics,muscle_system:dynamics.muscle_system,joint_steps:dynamics.joint_steps,
    next_segments,next_fiber_lengths,next_muscle_kinematics,next_activation_states,
    model_status:"sandbox_estimate" as const,
    assumptions:["单步顺序为当前骨骼姿态运动学、肌腱-肌纤维串联弹性求解、Hill肌力、审核力臂净力矩和单自由度关节积分。",
      "输出的next_segments、next_fiber_lengths、next_muscle_kinematics和next_activation_states必须作为下一步状态输入，形成显式离散闭环。",
      "关节积分发生在当前姿态几何求解之后，因此新关节角度在下一模拟步进入肌肉长度计算；这是显式时间步而非隐式耦合求解。",
      "尚无全身多体惯性耦合、骨段平移、地面接触、肌肉绕骨包裹、腱膜粘弹性、感觉神经反馈或人体个体校准。",
      "仅限数值沙盒研究，禁止直接控制现实人体、外骨骼或医疗设备。"]};
}