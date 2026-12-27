import { evaluateRevoluteSkeletonForwardKinematics, type RevoluteSkeletonActuator } from "./human-revolute-skeleton-forward-kinematics";
import type { SkeletonJointDefinition } from "./human-skeleton-hierarchy";
import { rotateInertiaTensorToWorld, transformBodyLocalPointToWorld, type SymmetricInertiaTensor, type Vector3 } from "./human-rigid-body-transform";

export type RevoluteBodyLocalProperties={
  body_id:string;
  attached_joint_id:string;
  center_of_mass_local_m:Vector3;
  mass_kg:number;
  inertia_local_kg_m2:SymmetricInertiaTensor;
};

/**
 * 从当前骨骼姿态重建旋转关节链所需的世界几何与惯性参数。
 * 这一步只做刚体局部参数到世界坐标的姿态变换，不计算接触、肌肉或动力学积分。
 */
export function buildRevoluteChainWorldStateFromSkeletonPose(input:{
  skeleton:SkeletonJointDefinition[];
  actuators:RevoluteSkeletonActuator[];
  bodies:RevoluteBodyLocalProperties[];
  generalized_coordinate_order?:string[];
}) {
  if(!Array.isArray(input.bodies)||input.bodies.length===0||input.bodies.length>512)throw new Error("刚体数量必须在1到512之间");
  const forward=evaluateRevoluteSkeletonForwardKinematics({
    skeleton:input.skeleton,actuators:input.actuators,
    end_effector_joint_id:input.actuators[0]?.joint_id??input.skeleton[0]?.joint_id??"",
    end_effector_local_offset_m:{x:0,y:0,z:0}
  });
  const poses=new Map(forward.joint_world_poses.map(pose=>[pose.joint_id,pose]));
  const actuatorById=new Map(input.actuators.map(actuator=>[actuator.joint_id,actuator]));
  if(actuatorById.size!==input.actuators.length)throw new Error("动力学执行器关节标识不得重复");
  const order=input.generalized_coordinate_order??input.actuators.map(actuator=>actuator.joint_id);
  if(order.length!==input.actuators.length||new Set(order).size!==order.length||order.some(id=>!actuatorById.has(id)))throw new Error("广义坐标顺序必须与执行器关节一一对应");
  const joints=order.map(id=>{
    const actuator=actuatorById.get(id)!;
    const pose=poses.get(id);
    if(!pose)throw new Error("动力学关节未绑定到骨骼姿态："+id);
    const axisLength=Math.hypot(actuator.axis_local.x,actuator.axis_local.y,actuator.axis_local.z);
    if(!Number.isFinite(axisLength)||axisLength<1e-10)throw new Error("关节局部旋转轴必须是有限非零向量："+id);
    const axis={x:actuator.axis_local.x/axisLength,y:actuator.axis_local.y/axisLength,z:actuator.axis_local.z/axisLength};
    const worldAxis=rotateBodyLocalPointToWorldDirection(axis,pose.orientation_world);
    return {joint_id:id,parent_joint_id:pose.parent_joint_id,origin_world_m:pose.position_world_m,axis_world:worldAxis};
  });
  const bodyIds=new Set<string>();
  const bodies=input.bodies.map(body=>{
    if(!body.body_id?.trim()||bodyIds.has(body.body_id))throw new Error("刚体标识必须非空且唯一");
    bodyIds.add(body.body_id);
    const pose=poses.get(body.attached_joint_id);
    if(!pose)throw new Error("刚体附着关节未绑定到骨骼姿态："+body.attached_joint_id);
    if(!Number.isFinite(body.mass_kg)||body.mass_kg<=0||body.mass_kg>1000)throw new Error("刚体质量必须大于零且不超过1000千克："+body.body_id);
    const center=transformBodyLocalPointToWorld(body.center_of_mass_local_m,pose.position_world_m,pose.orientation_world);
    const inertia=rotateInertiaTensorToWorld(body.inertia_local_kg_m2,pose.orientation_world);
    return {body_id:body.body_id,attached_joint_id:body.attached_joint_id,center_of_mass_world_m:center,mass_kg:body.mass_kg,inertia_world_kg_m2:inertia};
  });
  return {
    generalized_coordinate_order:order,
    joints,bodies,
    joint_world_poses:forward.joint_world_poses,
    model_status:"sandbox_estimate" as const,
    execution:"not_executed" as const,
    assumptions:[
      "每个刚体质心和惯性张量以其附着骨骼关节局部坐标定义，并按当前骨骼世界姿态变换到世界坐标。",
      "惯性张量使用 I_world=R I_local R^T；刚体质量保持不变。",
      "关节轴从局部执行器轴变换到当前关节世界姿态；关节原点取骨骼 FK 世界位置。",
      "该适配器不计算浮动基座运动、软组织形变、科氏/离心力、肌肉力、地面接触或动力学积分。",
      "刚体附着关系和局部惯性参数必须来自已审核的人体分段模型；错误输入不会被自动校正。",
      "仅用于沙盒研究，不可直接用于真实人体、外骨骼或医疗设备控制。"
    ]
  };
}

function rotateBodyLocalPointToWorldDirection(vector:Vector3,orientation:{x:number;y:number;z:number;w:number}):Vector3 {
  const {x,y,z,w}=orientation;
  const qv={x,y,z};
  const cross1={x:qv.y*vector.z-qv.z*vector.y,y:qv.z*vector.x-qv.x*vector.z,z:qv.x*vector.y-qv.y*vector.x};
  const cross2={x:qv.y*cross1.z-qv.z*cross1.y,y:qv.z*cross1.x-qv.x*cross1.z,z:qv.x*cross1.y-qv.y*cross1.x};
  return {x:vector.x+2*(w*cross1.x+cross2.x),y:vector.y+2*(w*cross1.y+cross2.y),z:vector.z+2*(w*cross1.z+cross2.z)};
}
