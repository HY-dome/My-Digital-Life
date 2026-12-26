import type { Vector3 } from "./human-rigid-body-transform";
export type SwingFootObstacleAabb={obstacle_id:string;min_world_m:Vector3;max_world_m:Vector3};
export type SwingFootTrajectoryPoint={time_seconds:number;phase:number;position_world_m:Vector3;velocity_world_mps:Vector3};
export type SwingFootTrajectoryInput={
  start_foot_world_m:Vector3;
  target_foot_world_m:Vector3;
  ground_normal_world:Vector3;
  duration_seconds:number;
  lift_height_m:number;
  sample_count:number;
  obstacles?:SwingFootObstacleAabb[];
  foot_clearance_radius_m?:number;
};
/**
 * Smooth quintic horizontal interpolation plus a zero-endpoint-velocity lift arc.
 * Generates geometry only; it never mutates a rig or issues an action command.
 */
export function createHumanSwingFootTrajectory(input:SwingFootTrajectoryInput){
  const vectors=[input.start_foot_world_m,input.target_foot_world_m,input.ground_normal_world];
  for(const [index,v] of vectors.entries())if([v.x,v.y,v.z].some(n=>!Number.isFinite(n)||Math.abs(n)>1e5))throw new Error("摆脚轨迹向量必须有限且有界："+index);
  if(!Number.isFinite(input.duration_seconds)||input.duration_seconds<0.2||input.duration_seconds>3)throw new Error("摆脚持续时间必须在0.2到3秒之间");
  if(!Number.isFinite(input.lift_height_m)||input.lift_height_m<0||input.lift_height_m>0.5)throw new Error("抬脚高度必须在0到0.5米之间");
  if(!Number.isInteger(input.sample_count)||input.sample_count<3||input.sample_count>101)throw new Error("轨迹采样数必须是3到101之间的整数");
  const normalLength=Math.hypot(input.ground_normal_world.x,input.ground_normal_world.y,input.ground_normal_world.z);
  if(normalLength<1e-9)throw new Error("地面法线必须非零");
  const n={x:input.ground_normal_world.x/normalLength,y:input.ground_normal_world.y/normalLength,z:input.ground_normal_world.z/normalLength};
  const delta={x:input.target_foot_world_m.x-input.start_foot_world_m.x,y:input.target_foot_world_m.y-input.start_foot_world_m.y,z:input.target_foot_world_m.z-input.start_foot_world_m.z};
  const obstacles=input.obstacles??[];\n  const clearance=input.foot_clearance_radius_m??0.08;\n  if(!Number.isFinite(clearance)||clearance<0||clearance>0.25)throw new Error("足部碰撞检测半径必须在0到0.25米之间");\n  for(const obstacle of obstacles){\n    if(!obstacle.obstacle_id||obstacle.obstacle_id.length>128)throw new Error("障碍物标识不能为空且不能超过128字符");\n    for(const [axis,min,max] of [["x",obstacle.min_world_m.x,obstacle.max_world_m.x],["y",obstacle.min_world_m.y,obstacle.max_world_m.y],["z",obstacle.min_world_m.z,obstacle.max_world_m.z]] as const){if(!Number.isFinite(min)||!Number.isFinite(max)||Math.abs(min)>1e5||Math.abs(max)>1e5||min>=max)throw new Error("障碍物包围盒边界无效："+axis);}\n  }\n  const points:SwingFootTrajectoryPoint[]=[];
  for(let i=0;i<input.sample_count;i++){
    const u=i/(input.sample_count-1),u2=u*u,u3=u2*u,u4=u3*u,u5=u4*u;
    const blend=10*u3-15*u4+6*u5,blendDerivative=30*u2-60*u3+30*u4;
    const liftProfile=16*u2*(1-u)*(1-u),liftDerivative=32*u*(1-u)*(1-2*u);
    const position={x:input.start_foot_world_m.x+delta.x*blend+n.x*input.lift_height_m*liftProfile,
      y:input.start_foot_world_m.y+delta.y*blend+n.y*input.lift_height_m*liftProfile,
      z:input.start_foot_world_m.z+delta.z*blend+n.z*input.lift_height_m*liftProfile};
    const velocity={x:(delta.x*blendDerivative+n.x*input.lift_height_m*liftDerivative)/input.duration_seconds,
      y:(delta.y*blendDerivative+n.y*input.lift_height_m*liftDerivative)/input.duration_seconds,
      z:(delta.z*blendDerivative+n.z*input.lift_height_m*liftDerivative)/input.duration_seconds};
    points.push({time_seconds:u*input.duration_seconds,phase:u,position_world_m:position,velocity_world_mps:velocity});
  }
  const collisions=points.flatMap((point,sample_index)=>obstacles.flatMap(obstacle=>{\n    const p=point.position_world_m,b=obstacle;\n    const dx=Math.max(b.min_world_m.x-p.x,0,p.x-b.max_world_m.x),dy=Math.max(b.min_world_m.y-p.y,0,p.y-b.max_world_m.y),dz=Math.max(b.min_world_m.z-p.z,0,p.z-b.max_world_m.z);\n    const clearanceDistance=Math.hypot(dx,dy,dz);\n    return clearanceDistance<=clearance?[{obstacle_id:b.obstacle_id,sample_index,time_seconds:point.time_seconds,distance_m:clearanceDistance}]:[];\n  }));\n  return {status:"trajectory_generated" as const,model:"quintic_swing_with_normal_lift" as const,duration_seconds:input.duration_seconds,
    lift_height_m:input.lift_height_m,sample_count:input.sample_count,points,collision_check:{status:collisions.length?"sampled_collision":"clear_at_samples" as const,foot_clearance_radius_m:clearance,checked_obstacle_count:obstacles.length,collisions},execution:"not_executed" as const,
    assumptions:["水平与目标方向采用五次多项式插值，端点速度和加速度为零。","抬脚沿地面法线采用平滑弧线，端点抬升量为零。","障碍物检查仅针对离散轨迹采样点与轴对齐包围盒，不构成连续路径无碰撞证明，也不检查足部形状、关节可达性、自碰撞、接触冲击或摩擦约束。","采样速度是脚端几何轨迹导数，不是经动力学验证的身体或关节速度。"]};
}
