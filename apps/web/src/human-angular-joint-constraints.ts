import type { Quaternion, Vector3 } from "./human-rigid-body-transform";

export type AngularJointConstraint =
  | { constraint_id:string; joint_type:"hinge"; parent_orientation_world:Quaternion; child_orientation_world:Quaternion; axis_parent_local:Vector3; min_angle_rad:number; max_angle_rad:number }
  | { constraint_id:string; joint_type:"ball"; parent_orientation_world:Quaternion; child_orientation_world:Quaternion; max_cone_angle_rad:number };

function normalize(q:Quaternion):Quaternion {
  const n=Math.hypot(q.x,q.y,q.z,q.w);
  if(!Number.isFinite(n)||n<1e-10) throw new Error("关节姿态四元数必须是有限且非零的向量");
  return {x:q.x/n,y:q.y/n,z:q.z/n,w:q.w/n};
}
function multiply(a:Quaternion,b:Quaternion):Quaternion {
  return normalize({x:a.w*b.x+a.x*b.w+a.y*b.z-a.z*b.y,y:a.w*b.y-a.x*b.z+a.y*b.w+a.z*b.x,
    z:a.w*b.z+a.x*b.y-a.y*b.x+a.z*b.w,w:a.w*b.w-a.x*b.x-a.y*b.y-a.z*b.z});
}
function inverse(q:Quaternion):Quaternion { const n=normalize(q); return {x:-n.x,y:-n.y,z:-n.z,w:n.w}; }
function dot(a:Vector3,b:Vector3):number { return a.x*b.x+a.y*b.y+a.z*b.z; }
function normalizedAxis(axis:Vector3):Vector3 {
  const n=Math.hypot(axis.x,axis.y,axis.z);
  if(!Number.isFinite(n)||n<1e-10) throw new Error("铰链关节旋转轴必须是有限且非零的向量");
  return {x:axis.x/n,y:axis.y/n,z:axis.z/n};
}
function wrapAngle(value:number):number { return Math.atan2(Math.sin(value),Math.cos(value)); }
function axisAngle(axis:Vector3,angle:number):Quaternion { const s=Math.sin(angle/2); return normalize({x:axis.x*s,y:axis.y*s,z:axis.z*s,w:Math.cos(angle/2)}); }

/** Projects relative joint orientation onto ideal hinge or spherical-cone limits; parent pose is held fixed. */
export function projectAngularJointConstraint(c:AngularJointConstraint) {
  if(!c.constraint_id.trim()) throw new Error("关节角度约束标识不能为空");
  const parent=normalize(c.parent_orientation_world),child=normalize(c.child_orientation_world);
  const relative=multiply(inverse(parent),child);
  let projected:Quaternion,angleBefore:number,angleAfter:number,violation:number;
  if(c.joint_type==="hinge"){
    if(!Number.isFinite(c.min_angle_rad)||!Number.isFinite(c.max_angle_rad)||c.min_angle_rad < -Math.PI||c.max_angle_rad>Math.PI||c.min_angle_rad>=c.max_angle_rad) throw new Error("铰链关节角度范围必须满足-π≤最小角度<最大角度≤π");
    const axis=normalizedAxis(c.axis_parent_local);
    const projection=dot({x:relative.x,y:relative.y,z:relative.z},axis);
    const twistNorm=Math.hypot(projection,relative.w);
    if(twistNorm<1e-10) throw new Error("无法从当前相对姿态提取铰链扭转角");
    const twist=normalize({x:axis.x*projection/twistNorm,y:axis.y*projection/twistNorm,z:axis.z*projection/twistNorm,w:relative.w/twistNorm});
    angleBefore=wrapAngle(2*Math.atan2(dot({x:twist.x,y:twist.y,z:twist.z},axis),twist.w));
    angleAfter=Math.min(c.max_angle_rad,Math.max(c.min_angle_rad,angleBefore));
    violation=Math.abs(angleBefore-angleAfter);
    projected=axisAngle(axis,angleAfter);
  } else {
    if(relative.w<0){ relative.x=-relative.x; relative.y=-relative.y; relative.z=-relative.z; relative.w=-relative.w; }
    if(!Number.isFinite(c.max_cone_angle_rad)||c.max_cone_angle_rad<0||c.max_cone_angle_rad>Math.PI) throw new Error("球窝关节锥形活动范围必须在0到π弧度之间");
    const vectorLength=Math.hypot(relative.x,relative.y,relative.z);
    angleBefore=2*Math.atan2(vectorLength,relative.w);
    angleAfter=Math.min(angleBefore,c.max_cone_angle_rad);
    violation=angleBefore-angleAfter;
    if(vectorLength<1e-10||violation<=1e-12) projected=relative;
    else { const scale=Math.sin(angleAfter/2)/vectorLength; projected=normalize({x:relative.x*scale,y:relative.y*scale,z:relative.z*scale,w:Math.cos(angleAfter/2)}); }
  }
  return {constraint_id:c.constraint_id,joint_type:c.joint_type,child_orientation_world:multiply(parent,projected),
    angle_before_rad:angleBefore,angle_after_rad:angleAfter,angular_violation_rad:violation,
    model_status:"sandbox_estimate" as const,assumptions:["父关节姿态固定，仅投影子关节相对姿态。",
      "铰链关节采用理想单轴扭转模型，直接移除非轴向摆动分量并限制扭转角。",
      "球窝关节采用相对旋转锥角限制，不包含非对称解剖活动包络。",
      "这是姿态投影，不计算约束力矩、角冲量或惯性耦合。",
      "仅用于沙盒研究，不可直接用于真实人体或设备控制。"]};
}