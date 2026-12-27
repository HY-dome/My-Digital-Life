import { evaluateMuscleKinematics, type ArticulatedSegmentDefinition, type MuscleAttachmentDefinition, type MuscleKinematicsPreviousState } from "./human-muscle-kinematics";
import { stepMuscleDrivenJointRuntime, type MuscleDrivenJointRuntimeInput } from "./human-muscle-joint-runtime";
import type { HumanMuscleSystemStepInput } from "./human-muscle-system-step";
import { evaluateHumanGroundContacts, type HumanGroundContactParameters } from "./human-ground-contact";
import { transformBodyLocalPointToWorld, type Vector3 } from "./human-rigid-body-transform";
import { evaluateHumanPostureStability, type SegmentMassProperty } from "./human-posture-stability";
import { planHumanBalanceRecoveryStep, type RecoveryFootSide } from "./human-balance-recovery-step";
import { createHumanSwingFootTrajectory, type SwingFootObstacleAabb } from "./human-swing-foot-trajectory";

type BaseMuscleInput=Omit<HumanMuscleSystemStepInput,"series_elastic_geometry"|"joint_pose_conditions">;
type JointRuntime=MuscleDrivenJointRuntimeInput["joint_runtime"];
export type HumanMuscleBiomechanicsRuntimeInput=BaseMuscleInput & {
  segments:ArticulatedSegmentDefinition[];
  attachments:MuscleAttachmentDefinition[];
  previous_muscle_kinematics:MuscleKinematicsPreviousState[];
  previous_fiber_lengths:Array<{muscle_id:string;fiber_length_m:number}>;
  tendon_parameters:Array<{muscle_id:string;tendon_slack_length_m:number;tendon_strain_at_max_isometric_force:number;tendon_curve_shape:number}>;
  tendon_wrap_path_candidates?:Array<{muscle_id:string;status:string;path_length_m:number}>;
  joint_runtime:JointRuntime;
  joint_angle_bindings:Array<{joint_id:string;segment_id:string}>;
  body_mass_properties?:SegmentMassProperty[];
  body_com_velocity_world_mps?:Vector3;
  recovery_step_planning?:{support_side:RecoveryFootSide;left_foot_world_m:Vector3;right_foot_world_m:Vector3;max_step_distance_m:number;min_step_distance_m?:number};
  recovery_step_trajectory?:{duration_seconds:number;lift_height_m:number;sample_count:number;obstacles?:SwingFootObstacleAabb[];foot_clearance_radius_m?:number};
  ground_contact?:{parameters:HumanGroundContactParameters;gravity_direction_world?:Vector3;points:Array<{contact_id:string;segment_id:string;local_point_m:Vector3;previous_point_world_m?:Vector3}>};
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
  const wrapCandidates=input.tendon_wrap_path_candidates??[];
  const wrapById=new Map(wrapCandidates.map(item=>[item.muscle_id,item]));
  if(wrapById.size!==wrapCandidates.length||wrapCandidates.some(item=>!item.muscle_id.trim()))throw new Error("肌腱绕骨候选标识不能为空或重复");
  if(wrapCandidates.some(item=>!muscleIds.includes(item.muscle_id)))throw new Error("肌腱绕骨候选引用了未知肌肉");
  for(const candidate of wrapCandidates){
    if(candidate.status!=="discrete_mesh_edge_candidate")throw new Error(`肌腱绕骨候选状态不可用于长度耦合：${candidate.muscle_id}`);
    if(!Number.isFinite(candidate.path_length_m)||candidate.path_length_m<=0||candidate.path_length_m>10)throw new Error(`肌腱绕骨候选长度无效：${candidate.muscle_id}`);
  }
  const effectiveMusculotendonLength=(muscleId:string)=>{
    const candidate=wrapById.get(muscleId);
    if(candidate)return candidate.path_length_m;
    const geometry=geometryById.get(muscleId);
    if(!geometry||!Number.isFinite(geometry.musculotendon_length_m)||geometry.musculotendon_length_m<=0)throw new Error(`肌肉姿态缺少有效肌腱长度：${muscleId}`);
    return geometry.musculotendon_length_m;
  };
  const joint_pose_conditions=input.joint_angle_bindings.map(binding=>{
    const segment=input.segments.find(item=>item.segment_id===binding.segment_id);
    if(!segment||!Number.isFinite(segment.joint_angle_radians)) throw new Error(`关节姿态缺少有效角度：${binding.joint_id}`);
    const musculotendon_length_by_muscle_m:Record<string,number>={};
    for(const muscleId of muscleIds){musculotendon_length_by_muscle_m[muscleId]=effectiveMusculotendonLength(muscleId);}
    return {joint_id:binding.joint_id,pose:{joint_angle_radians:segment.joint_angle_radians!,musculotendon_length_by_muscle_m}};
  });
  const fiberById=new Map(input.previous_fiber_lengths.map(item=>[item.muscle_id,item.fiber_length_m]));
  const tendonById=new Map(input.tendon_parameters.map(item=>[item.muscle_id,item]));
  const series_elastic_geometry=muscleIds.map(muscle_id=>{const geometry=geometryById.get(muscle_id),fiberLength=fiberById.get(muscle_id),tendon=tendonById.get(muscle_id);if(!geometry||fiberLength===undefined||!tendon)throw new Error(`肌肉串联弹性输入不完整：${muscle_id}`);return {muscle_id,musculotendon_length_m:effectiveMusculotendonLength(muscle_id),previous_fiber_length_m:fiberLength,tendon_slack_length_m:tendon.tendon_slack_length_m,tendon_strain_at_max_isometric_force:tendon.tendon_strain_at_max_isometric_force,tendon_curve_shape:tendon.tendon_curve_shape};});
  let ground_contact:ReturnType<typeof evaluateHumanGroundContacts>|undefined;
  let next_ground_contact_points:Array<{contact_id:string;segment_id:string;point_world_m:Vector3}>|undefined;
  const contactTorqueByJoint=new Map<string,number>();
  let posture_stability:ReturnType<typeof evaluateHumanPostureStability>|undefined;
  let recovery_step_plan:ReturnType<typeof planHumanBalanceRecoveryStep>|null=null;
  let recovery_step_trajectory:ReturnType<typeof createHumanSwingFootTrajectory>|null=null;
  if(input.ground_contact){
    const frameById=new Map(kinematics.segment_frames.map(frame=>[frame.segment_id,frame]));
    const segmentById=new Map(input.segments.map(segment=>[segment.segment_id,segment]));
    const contactPoints=input.ground_contact.points.map(point=>{const frame=frameById.get(point.segment_id);if(!frame)throw new Error(`地面接触点引用未知骨骼段：${point.segment_id}`);return {contact_id:point.contact_id,segment_id:point.segment_id,point_world_m:transformBodyLocalPointToWorld(point.local_point_m,frame.position,frame.orientation),previous_point_world_m:point.previous_point_world_m};});
    ground_contact=evaluateHumanGroundContacts(input.ground_contact.parameters,contactPoints,input.elapsed_seconds);
    next_ground_contact_points=contactPoints.map(point=>({contact_id:point.contact_id,segment_id:point.segment_id,point_world_m:point.point_world_m}));
    if(input.body_mass_properties){
      posture_stability=evaluateHumanPostureStability({segment_frames:kinematics.segment_frames,mass_properties:input.body_mass_properties,
        support_points:ground_contact.contacts.filter(contact=>contact.contact_active).map(contact=>{const normal=input.ground_contact!.parameters.ground_normal_world;const length=Math.hypot(normal.x,normal.y,normal.z);const unit={x:normal.x/length,y:normal.y/length,z:normal.z/length};const offset={x:contact.point_world_m.x-input.ground_contact!.parameters.ground_point_world_m.x,y:contact.point_world_m.y-input.ground_contact!.parameters.ground_point_world_m.y,z:contact.point_world_m.z-input.ground_contact!.parameters.ground_point_world_m.z};const distance=offset.x*unit.x+offset.y*unit.y+offset.z*unit.z;return {contact_id:contact.contact_id,point_world_m:{x:contact.point_world_m.x-unit.x*distance,y:contact.point_world_m.y-unit.y*distance,z:contact.point_world_m.z-unit.z*distance}};}),
        ground_point_world_m:input.ground_contact.parameters.ground_point_world_m,ground_normal_world:input.ground_contact.parameters.ground_normal_world,
        gravity_direction_world:input.ground_contact.gravity_direction_world??{x:0,y:-1,z:0},center_of_mass_velocity_world_mps:input.body_com_velocity_world_mps});
      const dynamicBalance=posture_stability.dynamic_balance;
      if(input.recovery_step_planning&&dynamicBalance?.stability==="outside_capture_region"&&dynamicBalance.capture_point_world_m){
        recovery_step_plan=planHumanBalanceRecoveryStep({...input.recovery_step_planning,capture_point_world_m:dynamicBalance.capture_point_world_m,
          ground_point_world_m:input.ground_contact.parameters.ground_point_world_m,ground_normal_world:input.ground_contact.parameters.ground_normal_world});
        if(input.recovery_step_trajectory&&recovery_step_plan.target_foot_world_m){
          recovery_step_trajectory=createHumanSwingFootTrajectory({...input.recovery_step_trajectory,
            start_foot_world_m:recovery_step_plan.start_foot_world_m,
            target_foot_world_m:recovery_step_plan.target_foot_world_m,
            ground_normal_world:input.ground_contact.parameters.ground_normal_world});
        }
      }
    }
    const jointFrameBySegment=new Map(kinematics.joint_frames.map(frame=>[frame.segment_id,frame]));
    const jointBySegment=new Map(input.joint_angle_bindings.map(binding=>[binding.segment_id,binding.joint_id]));
    for(const contact of ground_contact.contacts){
      let segmentId:string|null=contact.segment_id;
      while(segmentId!==null){
        const jointId=jointBySegment.get(segmentId),jointFrame=jointFrameBySegment.get(segmentId);
        if(jointId&&jointFrame){
          const lever={x:contact.point_world_m.x-jointFrame.joint_origin_world_m.x,y:contact.point_world_m.y-jointFrame.joint_origin_world_m.y,z:contact.point_world_m.z-jointFrame.joint_origin_world_m.z};
          const force=contact.force_world_newtons;
          const moment={x:lever.y*force.z-lever.z*force.y,y:lever.z*force.x-lever.x*force.z,z:lever.x*force.y-lever.y*force.x};
          const torque=moment.x*jointFrame.joint_axis_world.x+moment.y*jointFrame.joint_axis_world.y+moment.z*jointFrame.joint_axis_world.z;
          contactTorqueByJoint.set(jointId,(contactTorqueByJoint.get(jointId)??0)+torque);
        }
        const segment=segmentById.get(segmentId);if(!segment)throw new Error(`接触力矩映射缺少骨骼段：${segmentId}`);segmentId=segment.parent_segment_id;
      }
    }
  }
  const runtimeInput:MuscleDrivenJointRuntimeInput={...input,joint_pose_conditions,series_elastic_geometry,joint_runtime:input.joint_runtime.map(runtime=>({...runtime,external_torque_newton_meters:(runtime.external_torque_newton_meters??0)+(contactTorqueByJoint.get(runtime.joint_id)??0)}))};
  const dynamics=stepMuscleDrivenJointRuntime(runtimeInput);
  const nextAngleByJoint=new Map(dynamics.joint_steps.map(item=>[item.joint_id,item.dynamics.next_state.angle_radians]));
  const next_segments=input.segments.map(segment=>{const binding=input.joint_angle_bindings.find(item=>item.segment_id===segment.segment_id);return binding?{...segment,joint_angle_radians:nextAngleByJoint.get(binding.joint_id)!}:segment;});
  const next_fiber_lengths=dynamics.muscle_system.series_elastic_solutions.map(item=>({muscle_id:item.muscle_id,fiber_length_m:item.fiber_length_m}));
  const next_muscle_kinematics=kinematics.muscles.map(item=>({muscle_id:item.muscle_id,musculotendon_length_m:item.musculotendon_length_m}));
  const activationById=new Map(dynamics.muscle_system.activation_steps.map(item=>[item.muscle_id,item.next_activation]));
  const next_activation_states=input.activation_states.map(state=>({...state,activation:activationById.get(state.muscle_id)!}));
  return {kinematics,muscle_system:dynamics.muscle_system,joint_steps:dynamics.joint_steps,ground_contact,posture_stability,recovery_step_plan,recovery_step_trajectory,
    sliding_contact_ids:ground_contact?.contacts.filter(contact=>contact.sliding).map(contact=>contact.contact_id)??[],
    contact_torques_by_joint:[...contactTorqueByJoint.entries()].map(([joint_id,torque_newton_meters])=>({joint_id,torque_newton_meters})),
    next_segments,next_fiber_lengths,next_muscle_kinematics,next_activation_states,next_ground_contact_points,
    effective_musculotendon_lengths:muscleIds.map(muscle_id=>({muscle_id,length_m:effectiveMusculotendonLength(muscle_id),source:wrapById.has(muscle_id)?"discrete_mesh_edge_candidate":"attachment_polyline"})),
    model_status:"sandbox_estimate" as const,
    assumptions:["单步顺序为当前骨骼姿态运动学、肌腱-肌纤维串联弹性求解、Hill肌力、审核力臂净力矩和单自由度关节积分。",
      "输出的next_segments、next_fiber_lengths、next_muscle_kinematics和next_activation_states必须作为下一步状态输入，形成显式离散闭环。",
      "关节积分发生在当前姿态几何求解之后，因此新关节角度在下一模拟步进入肌肉长度计算；这是显式时间步而非隐式耦合求解。",
      "调用方可提供离散肌腱绕骨候选长度覆盖附着点折线长度，并用于串联弹性平衡和关节姿态长度条件；候选仍非连续曲面解或真实解剖路径，需由上游逐帧重新计算并审查。",
      "可选地面接触使用平面罚函数模型，并将接触力通过关节轴与关节中心的力矩投影加入对应关节外力矩；可选质量属性计算全身质心与支撑多边形静态稳定裕度；显式提供质心速度时可计算线性倒立摆捕获点估计；仅在捕获点越界且调用方提供明确支撑侧与双脚位置时生成限幅恢复迈步计划；若同时提供轨迹参数，则生成带位置和速度采样的摆脚轨迹。计划与轨迹均不执行。尚无全身多体惯性耦合、骨段平移自由度、足底压力分布、肌肉绕骨包裹、腱膜粘弹性、感觉神经反馈或人体个体校准。",
      "仅限数值沙盒研究，禁止直接控制现实人体、外骨骼或医疗设备。"]};
}