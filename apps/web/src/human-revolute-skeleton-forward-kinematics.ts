import { evaluateSkeletonWorldPoses, type SkeletonJointDefinition } from "./human-skeleton-hierarchy";
import { transformBodyLocalPointToWorld, type Quaternion, type Vector3 } from "./human-rigid-body-transform";

export type RevoluteSkeletonActuator = {
  joint_id:string;
  axis_local:{x:number;y:number;z:number};
  angle_radians:number;
  minimum_angle_radians:number;
  maximum_angle_radians:number;
};

function multiplyQuaternion(a:Quaternion,b:Quaternion):Quaternion {
  return {
    x:a.w*b.x+a.x*b.w+a.y*b.z-a.z*b.y,
    y:a.w*b.y-a.x*b.z+a.y*b.w+a.z*b.x,
    z:a.w*b.z+a.x*b.y-a.y*b.x+a.z*b.w,
    w:a.w*b.w-a.x*b.x-a.y*b.y-a.z*b.z
  };
}
function axisAngle(axis:{x:number;y:number;z:number},angle:number):Quaternion {
  const length=Math.hypot(axis.x,axis.y,axis.z);
  if(!Number.isFinite(length)||length<1e-10)throw new Error("关节局部旋转轴必须是有限且非零向量");
  const half=angle/2,sine=Math.sin(half)/length;
  return {x:axis.x*sine,y:axis.y*sine,z:axis.z*sine,w:Math.cos(half)};
}
function validateVector(v:Vector3,label:string):void {
  if(!v||![v.x,v.y,v.z].every(Number.isFinite)||[v.x,v.y,v.z].some(value=>Math.abs(value)>10))throw new Error(label+"必须是有限且不超过10米的三维向量");
}

/**
 * 将旋转关节角度应用到骨骼绑定姿态，再通过现有骨骼层级前向运动学计算世界姿态。
 * 角度是相对绑定姿态的局部旋转；旋转轴定义在该关节的局部坐标系中。
 */
export function evaluateRevoluteSkeletonForwardKinematics(input:{
  skeleton:SkeletonJointDefinition[];
  actuators:RevoluteSkeletonActuator[];
  end_effector_joint_id:string;
  end_effector_local_offset_m:Vector3;
  target_world_m?:Vector3;
}) {
  if(!Array.isArray(input.actuators)||input.actuators.length===0||input.actuators.length>128)throw new Error("旋转执行关节数量必须在1到128之间");
  const skeletonById=new Map(input.skeleton.map(joint=>[joint.joint_id,joint]));
  if(skeletonById.size!==input.skeleton.length)throw new Error("骨骼关节标识必须唯一");
  const actuatorIds=new Set<string>();
  for(const actuator of input.actuators){
    if(!skeletonById.has(actuator.joint_id))throw new Error("执行关节未绑定到骨骼："+actuator.joint_id);
  }
  const actuated=input.skeleton.map(joint=>{
    const actuator=input.actuators.find(item=>item.joint_id===joint.joint_id);
    if(!actuator)return {...joint,local_position_m:{...joint.local_position_m},local_orientation:{...joint.local_orientation}};
    if(actuatorIds.has(actuator.joint_id))throw new Error("旋转执行关节标识必须唯一");
    actuatorIds.add(actuator.joint_id);
    if(!Number.isFinite(actuator.angle_radians)||!Number.isFinite(actuator.minimum_angle_radians)||!Number.isFinite(actuator.maximum_angle_radians)||
      actuator.minimum_angle_radians>actuator.maximum_angle_radians||Math.abs(actuator.minimum_angle_radians)>Math.PI*4||Math.abs(actuator.maximum_angle_radians)>Math.PI*4)throw new Error("关节角度及限位必须是有效且在±4π弧度内的数值："+joint.joint_id);
    if(actuator.angle_radians<actuator.minimum_angle_radians-1e-9||actuator.angle_radians>actuator.maximum_angle_radians+1e-9)throw new Error("关节角度超出限位："+joint.joint_id);
    const rotation=axisAngle(actuator.axis_local,actuator.angle_radians);
    return {...joint,local_position_m:{...joint.local_position_m},local_orientation:multiplyQuaternion(joint.local_orientation,rotation)};
  });
  validateVector(input.end_effector_local_offset_m,"末端局部偏移");
  if(input.target_world_m)validateVector(input.target_world_m,"目标世界位置");
  const poses=evaluateSkeletonWorldPoses(actuated);
  const endPose=poses.find(pose=>pose.joint_id===input.end_effector_joint_id);
  if(!endPose)throw new Error("末端执行器未绑定到骨骼关节："+input.end_effector_joint_id);
  const endEffectorWorld=transformBodyLocalPointToWorld(input.end_effector_local_offset_m,endPose.position_world_m,endPose.orientation_world);
  const error=input.target_world_m?Math.hypot(endEffectorWorld.x-input.target_world_m.x,endEffectorWorld.y-input.target_world_m.y,endEffectorWorld.z-input.target_world_m.z):null;
  return {
    joint_world_poses:poses,
    end_effector_world_m:endEffectorWorld,
    target_world_m:input.target_world_m??null,
    position_error_m:error,
    generalized_coordinate_order:input.actuators.map(actuator=>actuator.joint_id),
    joint_angles_radians:Object.fromEntries(input.actuators.map(actuator=>[actuator.joint_id,actuator.angle_radians])),
    model_status:"sandbox_estimate" as const,
    execution:"not_executed" as const,
    assumptions:[
      "执行器角度相对于骨骼绑定姿态的局部旋转，旋转轴以关节局部坐标定义。",
      "使用四元数将轴角旋转后乘到绑定局部姿态，再调用单根骨骼层级前向运动学。",
      "末端位置由末端关节世界姿态变换局部偏移得到；偏移必须在末端关节局部坐标系中。",
      "该模块不自动把逆运动学输出写入骨骼、不执行动力学，也不处理肌肉、碰撞、接触或软组织。",
      "输入绑定姿态、关节轴和执行器角度需要来自同一骨架定义；结果仅用于沙盒研究。"
    ]
  };
}
