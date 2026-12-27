import { evaluateSkeletonWorldPoses, type SkeletonJointDefinition } from "./human-skeleton-hierarchy";
import type { RevoluteSkeletonActuator } from "./human-revolute-skeleton-forward-kinematics";
import type { TimestampedRigFrame } from "./timestamped-rig-pose-buffer";
import type { RigSkeleton } from "./rig-retargeter";

function multiply(a:{x:number;y:number;z:number;w:number},b:{x:number;y:number;z:number;w:number}) {
  const q={x:a.w*b.x+a.x*b.w+a.y*b.z-a.z*b.y,y:a.w*b.y-a.x*b.z+a.y*b.w+a.z*b.x,
    z:a.w*b.z+a.x*b.y-a.y*b.x+a.z*b.w,w:a.w*b.w-a.x*b.x-a.y*b.y-a.z*b.z};
  const n=Math.hypot(q.x,q.y,q.z,q.w);
  if(!Number.isFinite(n)||n<1e-10)throw new Error("模拟关节局部姿态四元数无效");
  return {x:q.x/n,y:q.y/n,z:q.z/n,w:q.w/n};
}
function axisAngle(axis:{x:number;y:number;z:number},angle:number) {
  const n=Math.hypot(axis.x,axis.y,axis.z);
  if(!Number.isFinite(n)||n<1e-10)throw new Error("模拟关节旋转轴必须是有限非零向量");
  const half=angle/2,s=Math.sin(half)/n;
  return {x:axis.x*s,y:axis.y*s,z:axis.z*s,w:Math.cos(half)};
}

/**
 * 将模拟骨架的局部关节姿态转换为现有 RigPosePlaybackController 使用的帧格式。
 * 需要显式提供模拟关节 ID 到渲染骨架关节名的映射；不猜测 MHR/GLTF 对应关系。
 */
export function createTimestampedRigFrameFromRevolutePose(input:{
  timestampMs:number;
  skeleton:SkeletonJointDefinition[];
  actuators:RevoluteSkeletonActuator[];
  rig_joint_names:Record<string,string>;
}):TimestampedRigFrame {
  if(!Number.isFinite(input.timestampMs))throw new Error("渲染帧时间戳必须是有限数值");
  evaluateSkeletonWorldPoses(input.skeleton);
  const indices=new Map(input.skeleton.map((joint,index)=>[joint.joint_id,index]));
  const actuatorById=new Map(input.actuators.map(actuator=>[actuator.joint_id,actuator]));
  if(actuatorById.size!==input.actuators.length)throw new Error("模拟执行器关节标识不得重复");
  const names=new Set<string>();
  const joints= input.skeleton.map(joint=>{
    const name=input.rig_joint_names[joint.joint_id];
    if(typeof name!=="string"||!name.trim()||names.has(name))throw new Error("渲染骨架关节名称映射必须完整且唯一："+joint.joint_id);
    names.add(name);
    const actuator=actuatorById.get(joint.joint_id);
    let orientation={...joint.local_orientation};
    if(actuator){
      if(!Number.isFinite(actuator.angle_radians)||!Number.isFinite(actuator.minimum_angle_radians)||!Number.isFinite(actuator.maximum_angle_radians)||
        actuator.minimum_angle_radians>actuator.maximum_angle_radians||actuator.angle_radians<actuator.minimum_angle_radians-1e-9||
        actuator.angle_radians>actuator.maximum_angle_radians+1e-9)throw new Error("渲染帧关节角度无效或超出限位："+joint.joint_id);
      orientation=multiply(orientation,axisAngle(actuator.axis_local,actuator.angle_radians));
    }
    const parentIndex=joint.parent_joint_id===null?-1:indices.get(joint.parent_joint_id);
    if(parentIndex===undefined)throw new Error("渲染帧关节父节点不存在："+joint.joint_id);
    return {name,parentIndex,position:[joint.local_position_m.x,joint.local_position_m.y,joint.local_position_m.z] as [number,number,number],
      quaternion:[orientation.x,orientation.y,orientation.z,orientation.w] as [number,number,number,number],scale:[1,1,1] as [number,number,number]};
  });
  const rig:RigSkeleton={joints};
  return {timestampMs:input.timestampMs,skeleton:rig};
}
