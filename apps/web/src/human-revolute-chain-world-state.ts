import { evaluateRevoluteSkeletonForwardKinematics, type RevoluteSkeletonActuator } from "./human-revolute-skeleton-forward-kinematics";
import type { SkeletonJointDefinition } from "./human-skeleton-hierarchy";
import { rotateInertiaTensorToWorld, transformBodyLocalPointToWorld, rotateBodyLocalVectorToWorld, type SymmetricInertiaTensor, type Vector3 } from "./human-rigid-body-transform";

export type RevoluteBodyLocalProperties={
  body_id:string; attached_joint_id:string; center_of_mass_local_m:Vector3;
  mass_kg:number; inertia_local_kg_m2:SymmetricInertiaTensor;
};

/** 根据当前骨骼姿态重建关节链世界几何、刚体质心与世界惯性张量。 */
export function buildRevoluteChainWorldStateFromSkeletonPose(input:{
  skeleton:SkeletonJointDefinition[]; actuators:RevoluteSkeletonActuator[];
  bodies:RevoluteBodyLocalProperties[]; generalized_coordinate_order?:string[];
}) {
  if(!Array.isArray(input.bodies)||input.bodies.length===0||input.bodies.length>512)throw new Error("刚体数量必须在1到512之间");
  if(!Array.isArray(input.actuators)||input.actuators.length===0||input.actuators.length>128)throw new Error("动力学执行器数量必须在1到128之间");
  const actuatorById=new Map(input.actuators.map(a=>[a.joint_id,a]));
  if(actuatorById.size!==input.actuators.length)throw new Error("动力学执行器关节标识不得重复");
  const order=input.generalized_coordinate_order??input.actuators.map(a=>a.joint_id);
  if(!Array.isArray(order)||order.length!==input.actuators.length||new Set(order).size!==order.length||order.some(id=>!actuatorById.has(id)))throw new Error("广义坐标顺序必须与执行器关节一一对应");
  const forward=evaluateRevoluteSkeletonForwardKinematics({
    skeleton:input.skeleton,actuators:input.actuators,
    end_effector_joint_id:order[0],end_effector_local_offset_m:{x:0,y:0,z:0}
  });
  const poses=new Map(forward.joint_world_poses.map(pose=>[pose.joint_id,pose]));
  const skeletonById=new Map(input.skeleton.map(joint=>[joint.joint_id,joint]));
  const nearestActuatedAncestor=(jointId:string):string|null=>{
    let parent=skeletonById.get(jointId)?.parent_joint_id??null;
    while(parent!==null&&!actuatorById.has(parent))parent=skeletonById.get(parent)?.parent_joint_id??null;
    return parent;
  };
  const joints=order.map(id=>{
    const actuator=actuatorById.get(id)!;
    const pose=poses.get(id);
    if(!pose)throw new Error("动力学关节未绑定到骨骼姿态："+id);
    const dynamicParent=nearestActuatedAncestor(id);
    const axisLength=Math.hypot(actuator.axis_local.x,actuator.axis_local.y,actuator.axis_local.z);
    if(!Number.isFinite(axisLength)||axisLength<1e-10)throw new Error("关节局部旋转轴必须是有限非零向量："+id);
    const localAxis={x:actuator.axis_local.x/axisLength,y:actuator.axis_local.y/axisLength,z:actuator.axis_local.z/axisLength};
    const worldAxis=rotateBodyLocalVectorToWorld(localAxis,pose.orientation_world);
    return {joint_id:id,parent_joint_id:dynamicParent,origin_world_m:pose.position_world_m,axis_world:worldAxis};
  });
  if(joints.filter(joint=>joint.parent_joint_id===null).length!==1)throw new Error("动力学关节链必须在折叠非执行骨骼节点后形成单根树");
  const bodyIds=new Set<string>();
  const bodies=input.bodies.map(body=>{
    if(!body.body_id?.trim()||bodyIds.has(body.body_id))throw new Error("刚体标识必须非空且唯一");
    bodyIds.add(body.body_id);
    const pose=poses.get(body.attached_joint_id);
    const dynamicAttachment=actuatorById.has(body.attached_joint_id)?body.attached_joint_id:nearestActuatedAncestor(body.attached_joint_id);
    if(!pose||dynamicAttachment===null)throw new Error("刚体附着骨骼必须属于某个动力学执行关节的后代："+body.attached_joint_id);
    if(!Number.isFinite(body.mass_kg)||body.mass_kg<=0||body.mass_kg>1000)throw new Error("刚体质量必须大于零且不超过1000千克："+body.body_id);
    const center=transformBodyLocalPointToWorld(body.center_of_mass_local_m,pose.position_world_m,pose.orientation_world);
    const inertia=rotateInertiaTensorToWorld(body.inertia_local_kg_m2,pose.orientation_world);
    return {body_id:body.body_id,attached_joint_id:dynamicAttachment,center_of_mass_world_m:center,mass_kg:body.mass_kg,inertia_world_kg_m2:inertia};
  });
  return {
    generalized_coordinate_order:[...order],joints,bodies,joint_world_poses:forward.joint_world_poses,
    model_status:"sandbox_estimate" as const,execution:"not_executed" as const,
    assumptions:[
      "刚体质心与惯性张量以附着关节局部坐标定义，按当前骨骼姿态变换到世界坐标；惯性张量使用 I_world=R I_local R^T。",
      "关节轴由局部执行器轴变换到当前关节世界姿态，关节原点取骨骼 FK 世界位置。",
      "骨骼层级中的非执行节点会折叠到最近的动力学祖先；刚体质心仍从其实际附着骨骼节点变换到世界坐标，再映射到最近执行祖先。",
      "不计算浮动基座、软组织形变、科氏/离心力、肌肉力、地面接触或动力学积分。",
      "刚体附着关系和局部惯性参数必须来自已审核的人体分段模型；仅用于沙盒研究。"
    ]
  };
}
