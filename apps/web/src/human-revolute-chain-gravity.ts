import { buildRevoluteJointBodyJacobians, type RevoluteJointWorldDefinition, type Vector3 } from "./human-revolute-joint-jacobian";

export type RevoluteGravityBody = {
  body_id:string;
  attached_joint_id:string;
  center_of_mass_world_m:Vector3;
  mass_kg:number;
};

/**
 * 使用虚功关系 Q_g = Σ Jvᵀ m g，将各刚体重力映射到旋转关节广义坐标。
 * 只计算平动重力对质心的贡献；刚体转动惯性不产生额外重力偶矩。
 */
export function evaluateRevoluteChainGravityGeneralizedForces(
  joints:RevoluteJointWorldDefinition[],
  bodies:RevoluteGravityBody[],
  gravity_world_m_per_s2:Vector3
) {
  if(!gravity_world_m_per_s2||![gravity_world_m_per_s2.x,gravity_world_m_per_s2.y,gravity_world_m_per_s2.z].every(Number.isFinite)||
    [gravity_world_m_per_s2.x,gravity_world_m_per_s2.y,gravity_world_m_per_s2.z].some(value=>Math.abs(value)>100)){
    throw new Error("世界重力加速度必须是有限且有界的三维向量");
  }
  if(!Array.isArray(bodies)||bodies.length===0||bodies.length>512) throw new Error("重力刚体数量必须在1到512之间");
  const ids=new Set<string>();
  for(const body of bodies){
    if(!body.body_id?.trim()||ids.has(body.body_id)) throw new Error("重力刚体标识不能为空且必须唯一");
    ids.add(body.body_id);
    if(!Number.isFinite(body.mass_kg)||body.mass_kg<=0||body.mass_kg>10000) throw new Error(`刚体${body.body_id}质量必须大于0且不超过10000千克`);
  }
  const kinematics=buildRevoluteJointBodyJacobians(joints,bodies.map(body=>({
    body_id:body.body_id,attached_joint_id:body.attached_joint_id,center_of_mass_world_m:body.center_of_mass_world_m
  })));
  const generalized=Array(kinematics.generalized_coordinate_order.length).fill(0);
  const contributions=bodies.map(body=>{
    const jacobian=kinematics.body_jacobians.find(item=>item.body_id===body.body_id)!;
    const force={x:body.mass_kg*gravity_world_m_per_s2.x,y:body.mass_kg*gravity_world_m_per_s2.y,z:body.mass_kg*gravity_world_m_per_s2.z};
    const perJoint=kinematics.generalized_coordinate_order.map((jointId,index)=>{
      const value=jacobian.linear_jacobian_world[0][index]*force.x+
        jacobian.linear_jacobian_world[1][index]*force.y+
        jacobian.linear_jacobian_world[2][index]*force.z;
      generalized[index]+=value;
      return {joint_id:jointId,generalized_gravity_force:value};
    });
    return {body_id:body.body_id,gravity_force_world_newtons:force,joint_contributions:perJoint};
  });
  if(generalized.some(value=>!Number.isFinite(value)||Math.abs(value)>1e8)) throw new Error("重力广义力超出数值安全范围");
  return {
    generalized_coordinate_order:kinematics.generalized_coordinate_order,
    generalized_gravity_force_newtons_or_newton_meters:generalized,
    body_contributions:contributions,
    model_status:"sandbox_estimate" as const,
    assumptions:[
      "按虚功关系 Q_g = Σ Jvᵀ m g，将刚体质心处的重力映射到广义坐标。",
      "当前仅支持固定世界轴旋转关节；返回量对旋转坐标为牛顿·米。",
      "只累计刚体附着关节及其祖先关节的贡献，非祖先关节列为零。",
      "刚体质量、质心、关节世界轴和原点必须来自同一时刻与同一世界坐标系。",
      "刚体被近似为质心点质量；不包含浮动根节点、平移自由度、软组织、接触、约束反力或科氏/离心项。",
      "仅用于沙盒研究，不可直接用于真实人体、外骨骼或医疗设备控制。"
    ]
  };
}
