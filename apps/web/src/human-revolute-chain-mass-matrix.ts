import { buildRevoluteJointBodyJacobians, type RevoluteJointWorldDefinition, type Vector3 } from "./human-revolute-joint-jacobian";
import { assembleGeneralizedMassMatrix, type WorldInertiaTensor } from "./human-generalized-mass-matrix";

export type RevoluteChainRigidBody = {
  body_id:string;
  attached_joint_id:string;
  center_of_mass_world_m:Vector3;
  mass_kg:number;
  inertia_world_kg_m2:WorldInertiaTensor;
};

/**
 * 将固定世界轴旋转关节链、刚体质心、质量与世界惯性张量连接起来，
 * 直接装配该关节链的广义质量矩阵。
 */
export function assembleRevoluteChainGeneralizedMassMatrix(
  joints:RevoluteJointWorldDefinition[],
  bodies:RevoluteChainRigidBody[]
) {
  const kinematics=buildRevoluteJointBodyJacobians(joints,bodies.map(body=>({
    body_id:body.body_id,
    attached_joint_id:body.attached_joint_id,
    center_of_mass_world_m:body.center_of_mass_world_m
  })));
  const jacobians=new Map(kinematics.body_jacobians.map(item=>[item.body_id,item]));
  const massInputs=bodies.map(body=>{
    const jacobian=jacobians.get(body.body_id);
    if(!jacobian) throw new Error(`刚体${body.body_id}缺少对应的运动学雅可比`);
    return {
      body_id:body.body_id,
      mass_kg:body.mass_kg,
      inertia_world_kg_m2:body.inertia_world_kg_m2,
      linear_jacobian_world:jacobian.linear_jacobian_world,
      angular_jacobian_world:jacobian.angular_jacobian_world
    };
  });
  const assembled=assembleGeneralizedMassMatrix(massInputs,joints.length);
  return {
    generalized_coordinate_order:kinematics.generalized_coordinate_order,
    ...assembled,
    model_status:"sandbox_estimate" as const,
    assumptions:[
      "雅可比由固定世界轴旋转关节链按刚体质心位置生成。",
      "每个刚体的质量和当前姿态下、关于质心的世界惯性张量必须由调用方提供。",
      "关节原点、关节轴与刚体质心必须来自同一时刻、同一世界坐标系。",
      "不包含浮动基座、平移关节、多自由度球关节、闭环约束或软组织质量。",
      "不自动推断人体分段质量、惯性、解剖关节轴或真实姿态。",
      "仅用于沙盒研究，不可直接用于真实人体、外骨骼或医疗设备控制。"
    ]
  };
}
