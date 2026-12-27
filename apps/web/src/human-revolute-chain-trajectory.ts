import { solveRevoluteChainInverseKinematics } from "./human-revolute-chain-inverse-kinematics";
import { createRevoluteControlTargetsFromIk, type RevoluteIkControlSettings } from "./human-revolute-ik-control-targets";
import { stepRevoluteChainMuscleDynamics } from "./human-revolute-chain-muscle-dynamics";
import type { JointMuscleTorqueResult } from "./human-joint-muscle-torque";
import type { HumanGroundContactParameters, HumanGroundContactPoint } from "./human-ground-contact";
import { buildRevoluteChainWorldStateFromSkeletonPose, type RevoluteBodyLocalProperties } from "./human-revolute-chain-world-state";
import { evaluateRevoluteSkeletonForwardKinematics, type RevoluteSkeletonActuator } from "./human-revolute-skeleton-forward-kinematics";
import type { SkeletonJointDefinition } from "./human-skeleton-hierarchy";
import type { Vector3 } from "./human-rigid-body-transform";

export type RevoluteTrajectoryFrame={
  target_world_m:Vector3;
  elapsed_seconds:number;
  joint_muscle_torques:JointMuscleTorqueResult[];
  ground_contact?:{parameters:HumanGroundContactParameters;points:HumanGroundContactPoint[]};
};

/**
 * 逐帧执行 IK→PD→广义动力学→骨骼 FK 的沙盒轨迹闭环。
 * 关节角和角速度跨帧保留；任一帧未收敛、超限或出现非有限状态时立即中止。
 */
export function runRevoluteChainTrajectory(input:{
  skeleton:SkeletonJointDefinition[];
  initial_actuators:RevoluteSkeletonActuator[];
  bodies:RevoluteBodyLocalProperties[];
  end_effector_joint_id:string;
  end_effector_local_offset_m:Vector3;
  control_settings:RevoluteIkControlSettings[];
  initial_generalized_velocity_radians_per_second?:number[];
  gravity_world_m_per_s2?:Vector3;
  frames:RevoluteTrajectoryFrame[];
  maximum_ik_iterations?:number;
  ik_position_tolerance_m?:number;
}) {
  const n=input.initial_actuators.length;
  if(n===0||n>128||!Array.isArray(input.frames)||input.frames.length===0||input.frames.length>1000)throw new Error("轨迹必须包含1到1000帧，且动力学关节数量在1到128之间");
  const order=input.initial_actuators.map(a=>a.joint_id);
  if(new Set(order).size!==n)throw new Error("初始执行器关节标识必须唯一");
  const limits=input.initial_actuators.map(a=>({joint_id:a.joint_id,minimum_radians:a.minimum_angle_radians,maximum_radians:a.maximum_angle_radians}));
  let position=input.initial_actuators.map(a=>a.angle_radians);
  let velocity=input.initial_generalized_velocity_radians_per_second?[...input.initial_generalized_velocity_radians_per_second]:Array(n).fill(0);
  if(velocity.length!==n||velocity.some(v=>!Number.isFinite(v)))throw new Error("初始关节速度维度不匹配或包含非有限数值");
  const completed:Array<Record<string,unknown>>=[];
  for(let frameIndex=0;frameIndex<input.frames.length;frameIndex++){
    const frame=input.frames[frameIndex];
    if(!frame||!frame.target_world_m||![frame.target_world_m.x,frame.target_world_m.y,frame.target_world_m.z].every(Number.isFinite)){
      return {status:"aborted" as const,failed_frame_index:frameIndex,reason:"目标位置包含无效数值",completed_frames:completed,final_generalized_position_radians:position,final_generalized_velocity_radians_per_second:velocity,execution:"not_executed" as const,model_status:"sandbox_estimate" as const};
    }
    if (!Number.isFinite(frame.elapsed_seconds) || frame.elapsed_seconds < 0.0001 || frame.elapsed_seconds > 0.02) {
      return {status:"aborted" as const,failed_frame_index:frameIndex,
        reason:"轨迹动力学时间步必须在0.0001到0.02秒之间",
        completed_frames:completed,final_generalized_position_radians:position,
        final_generalized_velocity_radians_per_second:velocity,
        execution:"not_executed" as const,model_status:"sandbox_estimate" as const};
    }
    if (!Array.isArray(frame.joint_muscle_torques)) {
      return {status:"aborted" as const,failed_frame_index:frameIndex,
        reason:"轨迹帧缺少有效的肌肉关节力矩数组",
        completed_frames:completed,final_generalized_position_radians:position,
        final_generalized_velocity_radians_per_second:velocity,
        execution:"not_executed" as const,model_status:"sandbox_estimate" as const};
    }
    const actuators=input.initial_actuators.map((actuator,index)=>({...actuator,angle_radians:position[index]}));
    let world:ReturnType<typeof buildRevoluteChainWorldStateFromSkeletonPose>;
    let currentPose:ReturnType<typeof evaluateRevoluteSkeletonForwardKinematics>;
    let control:ReturnType<typeof createRevoluteControlTargetsFromIk>;
    try {
      world=buildRevoluteChainWorldStateFromSkeletonPose({skeleton:input.skeleton,actuators,bodies:input.bodies,generalized_coordinate_order:order});
      currentPose=evaluateRevoluteSkeletonForwardKinematics({skeleton:input.skeleton,actuators,end_effector_joint_id:input.end_effector_joint_id,end_effector_local_offset_m:input.end_effector_local_offset_m});
      const ikInput={
        joints:world.joints,end_effector_joint_id:input.end_effector_joint_id,
        end_effector_world_m:currentPose.end_effector_world_m,target_world_m:frame.target_world_m,
        joint_angles_radians:Object.fromEntries(order.map((id,index)=>[id,position[index]])),
        joint_limits:limits,maximum_iterations:input.maximum_ik_iterations??40,
        position_tolerance_m:input.ik_position_tolerance_m??0.005
      };
      control=createRevoluteControlTargetsFromIk({inverse_kinematics:ikInput,control_settings:input.control_settings});
    } catch (cause) {
      return {status:"aborted" as const,failed_frame_index:frameIndex,
        reason:cause instanceof Error ? cause.message : "骨架世界状态或 IK 求解失败",
        completed_frames:completed,final_generalized_position_radians:position,
        final_generalized_velocity_radians_per_second:velocity,
        execution:"not_executed" as const,model_status:"sandbox_estimate" as const};
    }
    if(!control.ready){
      return {status:"aborted" as const,failed_frame_index:frameIndex,reason:control.reason,failed_inverse_kinematics:control.inverse_kinematics,
        completed_frames:completed,final_generalized_position_radians:position,final_generalized_velocity_radians_per_second:velocity,
        execution:"not_executed" as const,model_status:"sandbox_estimate" as const};
    }
    let dynamics:ReturnType<typeof stepRevoluteChainMuscleDynamics>;
    try {
      dynamics=stepRevoluteChainMuscleDynamics({
        joints:world.joints,bodies:world.bodies,joint_muscle_torques:frame.joint_muscle_torques,
        gravity_world_m_per_s2:input.gravity_world_m_per_s2,ground_contact:frame.ground_contact,
        generalized_position_radians:position,generalized_velocity_radians_per_second:velocity,
        elapsed_seconds:frame.elapsed_seconds,control_targets:control.control_targets
      });
    } catch (cause) {
      return {status:"aborted" as const,failed_frame_index:frameIndex,
        reason:cause instanceof Error ? cause.message : "动力学求解失败",
        completed_frames:completed,final_generalized_position_radians:position,
        final_generalized_velocity_radians_per_second:velocity,
        execution:"not_executed" as const,model_status:"sandbox_estimate" as const};
    }
    const nextPosition=dynamics.generalized_position;
    const nextVelocity=dynamics.generalized_velocity_per_second;
    if(nextPosition.length!==n||nextVelocity.length!==n||[...nextPosition,...nextVelocity].some(value=>!Number.isFinite(value))){
      return {status:"aborted" as const,failed_frame_index:frameIndex,reason:"动力学积分产生非有限或维度错误的状态",completed_frames:completed,
        final_generalized_position_radians:position,final_generalized_velocity_radians_per_second:velocity,
        execution:"not_executed" as const,model_status:"sandbox_estimate" as const};
    }
    const exceeded=order.find((id,index)=>nextPosition[index]<limits[index].minimum_radians-1e-8||nextPosition[index]>limits[index].maximum_radians+1e-8);
    if(exceeded){
      return {status:"aborted" as const,failed_frame_index:frameIndex,reason:"动力学积分后关节超出角度限位："+exceeded,
        completed_frames:completed,final_generalized_position_radians:position,final_generalized_velocity_radians_per_second:velocity,
        execution:"not_executed" as const,model_status:"sandbox_estimate" as const};
    }
    const nextActuators=input.initial_actuators.map((actuator,index)=>({...actuator,angle_radians:nextPosition[index]}));
    let nextWorld:ReturnType<typeof buildRevoluteChainWorldStateFromSkeletonPose>;
    let nextPose:ReturnType<typeof evaluateRevoluteSkeletonForwardKinematics>;
    try {
      nextWorld=buildRevoluteChainWorldStateFromSkeletonPose({skeleton:input.skeleton,actuators:nextActuators,bodies:input.bodies,generalized_coordinate_order:order});
      nextPose=evaluateRevoluteSkeletonForwardKinematics({skeleton:input.skeleton,actuators:nextActuators,end_effector_joint_id:input.end_effector_joint_id,end_effector_local_offset_m:input.end_effector_local_offset_m});
    } catch (cause) {
      return {status:"aborted" as const,failed_frame_index:frameIndex,
        reason:cause instanceof Error ? cause.message : "积分后骨架 FK 重建失败",
        completed_frames:completed,final_generalized_position_radians:position,
        final_generalized_velocity_radians_per_second:velocity,
        execution:"not_executed" as const,model_status:"sandbox_estimate" as const};
    }
    if (![nextPose.end_effector_world_m.x,nextPose.end_effector_world_m.y,nextPose.end_effector_world_m.z].every(Number.isFinite)) {
      return {status:"aborted" as const,failed_frame_index:frameIndex,
        reason:"积分后 FK 产生非有限末端执行器位置",
        completed_frames:completed,final_generalized_position_radians:position,
        final_generalized_velocity_radians_per_second:velocity,
        execution:"not_executed" as const,model_status:"sandbox_estimate" as const};
    }
    const frameResult={
      frame_index:frameIndex,elapsed_seconds:frame.elapsed_seconds,target_world_m:frame.target_world_m,
      inverse_kinematics:control.inverse_kinematics,
      control_targets:control.control_targets,
      generalized_acceleration_radians_per_second_squared:dynamics.generalized_acceleration_per_second_squared,
      generalized_position_radians:[...nextPosition],
      generalized_velocity_radians_per_second:[...nextVelocity],
      end_effector_world_m:nextPose.end_effector_world_m,
      target_position_error_m:Math.hypot(nextPose.end_effector_world_m.x-frame.target_world_m.x,nextPose.end_effector_world_m.y-frame.target_world_m.y,nextPose.end_effector_world_m.z-frame.target_world_m.z),
      joint_world_state:nextWorld.joints,body_world_state:nextWorld.bodies
    };
    completed.push(frameResult);
    position=[...nextPosition];velocity=[...nextVelocity];
  }
  return {
    status:"completed" as const,completed_frames:completed,
    final_generalized_position_radians:position,final_generalized_velocity_radians_per_second:velocity,
    execution:"not_executed" as const,model_status:"sandbox_estimate" as const,
    assumptions:[
      "每帧按当前关节角重建关节世界轴/原点、刚体质心和世界惯性张量，再执行位置 IK、PD 控制、单步广义动力学和骨骼 FK。",
      "关节角与角速度跨帧 warm-start；任何 IK 未收敛、非有限状态或动力学越限均立即中止，不继续后续帧。",
      "每帧肌肉关节力矩由调用方提供；此调度器不自动重算肌肉纤维状态、肌腱状态或随姿态变化的肌肉力臂。",
      "当前动力学仍缺少完整科氏/离心项、被动关节力、约束稳定求解、浮动基座及软组织模型；每帧采用姿态更新后的质量矩阵和惯性参数。",
      "该闭环是数值沙盒轨迹验证，不连接渲染器、不驱动真实模型、不执行外部设备控制。"
    ]
  };
}
