import { evaluateHumanGroundContacts, type HumanGroundContactParameters, type HumanGroundContactPoint } from "./human-ground-contact";
import type { RevoluteChainRigidBody } from "./human-revolute-chain-mass-matrix";
import { buildRevoluteJointBodyJacobians, type RevoluteJointWorldDefinition, type Vector3 } from "./human-revolute-joint-jacobian";

/**
 * 将接触点世界反作用力按 Q_c = Σ Jv_contactᵀ F_contact 映射到旋转关节广义力。
 * 每个接触点的 segment_id 必须与刚体 body_id 对应；刚体提供其所属关节。
 */
export function evaluateRevoluteChainGroundContactGeneralizedForces(input:{
  joints:RevoluteJointWorldDefinition[];
  bodies:RevoluteChainRigidBody[];
  parameters:HumanGroundContactParameters;
  points:HumanGroundContactPoint[];
  elapsed_seconds:number;
}) {
  const bodyById=new Map(input.bodies.map(body=>[body.body_id,body]));
  for(const point of input.points){
    if(!bodyById.has(point.segment_id)) throw new Error(`接触点${point.contact_id}引用了未提供的刚体段：${point.segment_id}`);
  }
  const contact=evaluateHumanGroundContacts(input.parameters,input.points,input.elapsed_seconds);
  const jacobians=buildRevoluteJointBodyJacobians(input.joints,input.points.map(point=>{
    const body=bodyById.get(point.segment_id)!;
    return {body_id:point.contact_id,attached_joint_id:body.attached_joint_id,center_of_mass_world_m:point.point_world_m};
  }));
  const generalized=Array(jacobians.generalized_coordinate_order.length).fill(0);
  const contributions=contact.contacts.map(item=>{
    const jacobian=jacobians.body_jacobians.find(value=>value.body_id===item.contact_id);
    if(!jacobian) throw new Error(`接触点${item.contact_id}缺少运动学雅可比`);
    const force=item.force_world_newtons as Vector3;
    const perJoint=jacobians.generalized_coordinate_order.map((jointId,index)=>{
      const value=jacobian.linear_jacobian_world[0][index]*force.x+
        jacobian.linear_jacobian_world[1][index]*force.y+
        jacobian.linear_jacobian_world[2][index]*force.z;
      generalized[index]+=value;
      return {joint_id:jointId,generalized_contact_force:value};
    });
    return {contact_id:item.contact_id,segment_id:item.segment_id,force_world_newtons:force,joint_contributions:perJoint};
  });
  if(generalized.some(value=>!Number.isFinite(value)||Math.abs(value)>1e8)) throw new Error("接触广义力超出数值安全范围");
  return {
    generalized_coordinate_order:jacobians.generalized_coordinate_order,
    generalized_contact_force_newtons_or_newton_meters:generalized,
    contact_result:contact,
    contact_contributions:contributions,
    model_status:"sandbox_estimate" as const,
    assumptions:[
      "接触力通过虚功关系 Q_c = Σ Jv_contactᵀ F_contact 映射到广义坐标。",
      "接触点 segment_id 必须与输入刚体 body_id 对应；该刚体的 attached_joint_id 定义其关节祖先链。",
      "接触点、关节轴、关节原点必须来自同一时刻、同一世界坐标系。",
      "地面模型仍是无限平面上的罚函数法向力与库仑上限阻尼摩擦，不是刚性互补约束求解器。",
      "只支持固定世界轴旋转关节；不包含浮动基座、平移自由度、静摩擦粘着、足底压力分布或软组织变形。",
      "仅用于数值沙盒，不得用于现实人体、外骨骼或医疗设备控制。"
    ]
  };
}
