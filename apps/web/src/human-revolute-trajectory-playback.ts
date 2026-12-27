import { createTimestampedRigFrameFromRevolutePose } from "./human-revolute-simulation-rig-frame";
import type { RevoluteSkeletonActuator } from "./human-revolute-skeleton-forward-kinematics";
import type { SkeletonJointDefinition } from "./human-skeleton-hierarchy";
import type { TimestampedRigFrame } from "./timestamped-rig-pose-buffer";

/** 将已完成的沙盒轨迹帧转换为现有时间戳 Rig 缓冲区可接收的姿态帧。 */
export function createTimestampedRigFramesFromTrajectory(input:{
  trajectory_status:"completed"|"aborted";
  start_timestamp_ms:number;
  skeleton:SkeletonJointDefinition[];
  actuators:RevoluteSkeletonActuator[];
  rig_joint_names:Record<string,string>;
  trajectory_frames:Array<{generalized_position_radians:number[]}>;
  elapsed_seconds_per_frame:number[];
}) {
  if(input.trajectory_status!=="completed")throw new Error("只有完整完成的轨迹可以转换为播放帧");
  if(!Number.isFinite(input.start_timestamp_ms))throw new Error("轨迹起始时间戳必须是有限数值");
  if(!Array.isArray(input.trajectory_frames)||input.trajectory_frames.length===0||input.trajectory_frames.length>1000||
    input.elapsed_seconds_per_frame.length!==input.trajectory_frames.length)throw new Error("轨迹姿态帧与时间步数组必须具有相同的有效长度");
  const order=input.actuators.map(actuator=>actuator.joint_id);
  if(new Set(order).size!==order.length||order.length===0)throw new Error("轨迹执行器关节标识必须非空且唯一");
  let timestamp=input.start_timestamp_ms;
  const frames:TimestampedRigFrame[]=[];
  for(let index=0;index<input.trajectory_frames.length;index++){
    const elapsed=input.elapsed_seconds_per_frame[index];
    if(!Number.isFinite(elapsed)||elapsed<0.0001||elapsed>0.02)throw new Error("轨迹播放时间步必须在0.0001到0.02秒之间");
    const positions=input.trajectory_frames[index].generalized_position_radians;
    if(positions.length!==order.length||positions.some(value=>!Number.isFinite(value)))throw new Error("轨迹关节角维度不匹配或包含非有限数值");
    timestamp+=elapsed*1000;
    const actuators=input.actuators.map((actuator,jointIndex)=>({...actuator,angle_radians:positions[jointIndex]}));
    frames.push(createTimestampedRigFrameFromRevolutePose({
      timestampMs:timestamp,skeleton:input.skeleton,actuators,rig_joint_names:input.rig_joint_names
    }));
  }
  return {
    frames,
    first_timestamp_ms:frames[0].timestampMs,
    last_timestamp_ms:frames[frames.length-1].timestampMs,
    execution:"not_executed" as const,
    model_status:"sandbox_estimate" as const,
    assumptions:[
      "只接受已完成的轨迹帧；未完成或中止的轨迹不应把部分结果伪装成完整播放序列。",
      "每帧时间戳按起始时间和每步积分时长累加，使用同一毫秒时钟域。",
      "输出帧采用模拟骨架的局部姿态；进入 MHR/GLTF 前仍需提供经审核的骨骼名称映射和重定向配置。",
      "此函数只生成可入缓冲区的帧，不启动播放、不操作渲染器，也不执行外部控制。"
    ]
  };
}
