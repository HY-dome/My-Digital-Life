import type { JointMuscleTorqueResult } from "./human-joint-muscle-torque";
import { assembleGeneralizedMuscleForces } from "./human-generalized-muscle-force";
import { assembleRevoluteChainGeneralizedMassMatrix, type RevoluteChainRigidBody } from "./human-revolute-chain-mass-matrix";
import type { RevoluteJointWorldDefinition } from "./human-revolute-joint-jacobian";
import { stepGeneralizedCoordinateDynamics } from "./human-generalized-coordinate-dynamics";
import { evaluateRevoluteChainGravityGeneralizedForces } from "./human-revolute-chain-gravity";
import { evaluateRevoluteChainGroundContactGeneralizedForces } from "./human-revolute-chain-ground-contact";
import type { HumanGroundContactParameters, HumanGroundContactPoint } from "./human-ground-contact";
import { calculateRevoluteJointControlTorques, type RevoluteJointControlTarget } from "./human-revolute-joint-pd-controller";

/**
 * 固定世界轴旋转关节链的沙盒肌肉驱动单步：
 * 关节链雅可比 → 广义质量矩阵 → 已审核肌肉关节力矩 → 广义肌肉力 → 广义坐标积分。
 */
export function stepRevoluteChainMuscleDynamics(input:{
  joints:RevoluteJointWorldDefinition[];
  bodies:RevoluteChainRigidBody[];
  joint_muscle_torques:JointMuscleTorqueResult[];
  gravity_world_m_per_s2?:{x:number;y:number;z:number};
  ground_contact?:{parameters:HumanGroundContactParameters;points:HumanGroundContactPoint[]};
  generalized_position_radians:number[];
  generalized_velocity_radians_per_second:number[];
  elapsed_seconds:number;
  control_targets?:RevoluteJointControlTarget[];
}) {
  const mass=assembleRevoluteChainGeneralizedMassMatrix(input.joints,input.bodies);
  const muscle=assembleGeneralizedMuscleForces(mass.generalized_coordinate_order,input.joint_muscle_torques);
  const gravity=input.gravity_world_m_per_s2
    ? evaluateRevoluteChainGravityGeneralizedForces(input.joints,input.bodies,input.gravity_world_m_per_s2)
    : {generalized_gravity_force_newtons_or_newton_meters:Array(mass.generalized_coordinate_order.length).fill(0),model_status:"sandbox_estimate" as const};
  const control=input.control_targets?.length
    ? calculateRevoluteJointControlTorques({generalized_coordinate_order:mass.generalized_coordinate_order,
        generalized_position_radians:input.generalized_position_radians,
        generalized_velocity_radians_per_second:input.generalized_velocity_radians_per_second,
        targets:input.control_targets})
    : {generalized_control_torque_newton_meters:Array(mass.generalized_coordinate_order.length).fill(0),
       joint_diagnostics:[],model_status:"sandbox_estimate" as const,execution:"not_executed" as const};
  const netGeneralizedForce=muscle.generalized_muscle_force_newton_meters.map((value,index)=>
    value+gravity.generalized_gravity_force_newtons_or_newton_meters[index]+control.generalized_control_torque_newton_meters[index]);
  const ground=input.ground_contact
    ? evaluateRevoluteChainGroundContactGeneralizedForces({
        joints:input.joints,bodies:input.bodies,parameters:input.ground_contact.parameters,
        points:input.ground_contact.points,elapsed_seconds:input.elapsed_seconds
      })
    : {generalized_contact_force_newtons_or_newton_meters:Array(mass.generalized_coordinate_order.length).fill(0),model_status:"sandbox_estimate" as const};
  const combinedGeneralizedForce=netGeneralizedForce.map((value,index)=>
    value+ground.generalized_contact_force_newtons_or_newton_meters[index]);
  const step=stepGeneralizedCoordinateDynamics({
    mass_matrix_kg_m2:mass.mass_matrix_kg_m2,
    net_generalized_force:combinedGeneralizedForce,
    generalized_position:input.generalized_position_radians,
    generalized_velocity_per_second:input.generalized_velocity_radians_per_second,
    elapsed_seconds:input.elapsed_seconds
  });
  return {
    generalized_coordinate_order:mass.generalized_coordinate_order,
    mass_matrix_kg_m2:mass.mass_matrix_kg_m2,
    generalized_muscle_force_newton_meters:muscle.generalized_muscle_force_newton_meters,
    generalized_control_torque_newton_meters:control.generalized_control_torque_newton_meters,
    control_diagnostics:control.joint_diagnostics,
    generalized_gravity_force_newtons_or_newton_meters:gravity.generalized_gravity_force_newtons_or_newton_meters,
    generalized_contact_force_newtons_or_newton_meters:ground.generalized_contact_force_newtons_or_newton_meters,
    net_generalized_force:combinedGeneralizedForce,
    ...step,
    model_status:"sandbox_estimate" as const,
    assumptions:[
      "当前闭环仅覆盖固定世界轴旋转关节和同名关节角广义坐标。",
      "刚体质量、质心、世界惯性张量及关节世界轴/原点必须由调用方提供并保持同一时刻与坐标系。",
      "肌肉关节力矩必须由已审核解剖拓扑、肌肉力模型和姿态适用的已审核力臂计算得到。",
      "净广义力包含肌肉力矩、可选的关节 PD 控制力矩、可选的刚体质心重力映射及可选的地面罚函数接触力；其他外力、被动关节力、科氏/离心项和刚性接触约束尚未接入。",
      "不支持浮动根节点、平移关节、多自由度球关节、闭环机构或真实人体自动参数辨识。",
      "仅用于沙盒研究，不可直接用于真实人体、外骨骼或医疗设备控制。"
    ]
  };
}
