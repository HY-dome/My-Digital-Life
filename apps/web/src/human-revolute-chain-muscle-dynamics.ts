import type { JointMuscleTorqueResult } from "./human-joint-muscle-torque";
import { assembleGeneralizedMuscleForces } from "./human-generalized-muscle-force";
import { assembleRevoluteChainGeneralizedMassMatrix, type RevoluteChainRigidBody } from "./human-revolute-chain-mass-matrix";
import type { RevoluteJointWorldDefinition } from "./human-revolute-joint-jacobian";
import { stepGeneralizedCoordinateDynamics } from "./human-generalized-coordinate-dynamics";

/**
 * 固定世界轴旋转关节链的沙盒肌肉驱动单步：
 * 关节链雅可比 → 广义质量矩阵 → 已审核肌肉关节力矩 → 广义肌肉力 → 广义坐标积分。
 */
export function stepRevoluteChainMuscleDynamics(input:{
  joints:RevoluteJointWorldDefinition[];
  bodies:RevoluteChainRigidBody[];
  joint_muscle_torques:JointMuscleTorqueResult[];
  generalized_position_radians:number[];
  generalized_velocity_radians_per_second:number[];
  elapsed_seconds:number;
}) {
  const mass=assembleRevoluteChainGeneralizedMassMatrix(input.joints,input.bodies);
  const muscle=assembleGeneralizedMuscleForces(mass.generalized_coordinate_order,input.joint_muscle_torques);
  const step=stepGeneralizedCoordinateDynamics({
    mass_matrix_kg_m2:mass.mass_matrix_kg_m2,
    net_generalized_force:muscle.generalized_muscle_force_newton_meters,
    generalized_position:input.generalized_position_radians,
    generalized_velocity_per_second:input.generalized_velocity_radians_per_second,
    elapsed_seconds:input.elapsed_seconds
  });
  return {
    generalized_coordinate_order:mass.generalized_coordinate_order,
    mass_matrix_kg_m2:mass.mass_matrix_kg_m2,
    generalized_muscle_force_newton_meters:muscle.generalized_muscle_force_newton_meters,
    ...step,
    model_status:"sandbox_estimate" as const,
    assumptions:[
      "当前闭环仅覆盖固定世界轴旋转关节和同名关节角广义坐标。",
      "刚体质量、质心、世界惯性张量及关节世界轴/原点必须由调用方提供并保持同一时刻与坐标系。",
      "肌肉关节力矩必须由已审核解剖拓扑、肌肉力模型和姿态适用的已审核力臂计算得到。",
      "净广义力当前只包含输入的肌肉力矩；重力、外力、被动关节力、阻尼、科氏/离心项和接触约束尚未接入。",
      "不支持浮动根节点、平移关节、多自由度球关节、闭环机构或真实人体自动参数辨识。",
      "仅用于沙盒研究，不可直接用于真实人体、外骨骼或医疗设备控制。"
    ]
  };
}
