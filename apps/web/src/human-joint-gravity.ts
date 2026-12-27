import { evaluateWholeBodyGravity, type BodyMassSegment, type Vector3 } from "./human-segment-gravity";

export type JointGravityInput = {
  joint_id: string;
  joint_origin_world_m: Vector3;
  joint_axis_world: Vector3;
  gravity_world_m_per_s2: Vector3;
  segments: BodyMassSegment[];
};

export function evaluateGravityTorqueAboutJointAxis(input: JointGravityInput) {
  if (!input.joint_id.trim()) throw new Error("关节标识不能为空");
  for (const [axis, value] of Object.entries(input.joint_axis_world)) {
    if (!Number.isFinite(value) || Math.abs(value) > 1) throw new Error(`关节旋转轴 ${axis} 分量必须在 -1 到 1 之间`);
  }
  const magnitude = Math.hypot(input.joint_axis_world.x, input.joint_axis_world.y, input.joint_axis_world.z);
  if (Math.abs(magnitude - 1) > 1e-6) throw new Error("关节旋转轴必须是单位向量");
  const gravity = evaluateWholeBodyGravity({ gravity_world_m_per_s2: input.gravity_world_m_per_s2,
    segments: input.segments, reference_point_world_m: input.joint_origin_world_m });
  const torque = gravity.total_gravity_torque_about_reference_newton_meters;
  const projected = torque.x * input.joint_axis_world.x + torque.y * input.joint_axis_world.y + torque.z * input.joint_axis_world.z;
  return { joint_id: input.joint_id, gravity_torque_newton_meters: projected,
    gravity_torque_world_vector_newton_meters: torque, whole_body_center_of_mass_world_m: gravity.whole_body_center_of_mass_world_m,
    total_mass_kg: gravity.total_mass_kg, model_status: "sandbox_estimate" as const,
    assumptions: ["将所有输入身体分段的重力力矩合成后，投影到调用方提供的单位关节轴。",
      "关节轴、关节原点、身体质心和重力向量必须使用同一世界坐标系。",
      "身体分段质量和质心必须来自经过审核的参数；本模块不推断人体解剖数据。",
      "未计算关节约束反力、肌肉力、接触力、其他关节耦合或运动过程中的质心变化。"] };
}