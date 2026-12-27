export type Vector3 = { x: number; y: number; z: number };
export type BodyMassSegment = { segment_id: string; mass_kg: number; center_of_mass_world_m: Vector3 };
export type GravityModelInput = { gravity_world_m_per_s2: Vector3; segments: BodyMassSegment[]; reference_point_world_m?: Vector3 };
export type SegmentGravityResult = { segment_id: string; mass_kg: number; gravity_force_newtons: Vector3; torque_about_reference_newton_meters: Vector3 };
export type WholeBodyGravityResult = {
  total_mass_kg: number;
  whole_body_center_of_mass_world_m: Vector3;
  total_gravity_force_newtons: Vector3;
  total_gravity_torque_about_reference_newton_meters: Vector3;
  segment_results: SegmentGravityResult[];
  model_status: "sandbox_estimate";
  assumptions: string[];
};

function finiteVector(value: Vector3, label: string): void {
  for (const [axis, component] of Object.entries(value)) if (!Number.isFinite(component) || Math.abs(component) > 100000) throw new Error(`${label}的${axis}分量必须是有限且有界的数值`);
}
function add(a: Vector3, b: Vector3): Vector3 { return { x: a.x + b.x, y: a.y + b.y, z: a.z + b.z }; }
function subtract(a: Vector3, b: Vector3): Vector3 { return { x: a.x - b.x, y: a.y - b.y, z: a.z - b.z }; }
function scale(v: Vector3, factor: number): Vector3 { return { x: v.x * factor, y: v.y * factor, z: v.z * factor }; }
function cross(a: Vector3, b: Vector3): Vector3 {
  return { x: a.y * b.z - a.z * b.y, y: a.z * b.x - a.x * b.z, z: a.x * b.y - a.y * b.x };
}

/**
 * Computes segment gravity loads, whole-body center of mass and gravity torque about an explicit reference point.
 * All positions must use the same world coordinate frame and meters; no anthropometric values are inferred.
 */
export function evaluateWholeBodyGravity(input: GravityModelInput): WholeBodyGravityResult {
  if (input.segments.length === 0) throw new Error("人体质量分段不能为空");
  finiteVector(input.gravity_world_m_per_s2, "重力加速度");
  const ids = input.segments.map((segment) => segment.segment_id);
  if (ids.some((id) => !id.trim()) || new Set(ids).size !== ids.length) throw new Error("身体分段标识不能为空或重复");
  const reference = input.reference_point_world_m ?? { x: 0, y: 0, z: 0 };
  finiteVector(reference, "参考点位置");
  let totalMass = 0;
  let weightedPosition: Vector3 = { x: 0, y: 0, z: 0 };
  const segmentResults = input.segments.map((segment) => {
    if (!Number.isFinite(segment.mass_kg) || segment.mass_kg <= 0 || segment.mass_kg > 1000) throw new Error(`身体分段 ${segment.segment_id} 的质量必须大于0且不超过1000千克`);
    finiteVector(segment.center_of_mass_world_m, `身体分段 ${segment.segment_id} 质心`);
    totalMass += segment.mass_kg;
    weightedPosition = add(weightedPosition, scale(segment.center_of_mass_world_m, segment.mass_kg));
    const force = scale(input.gravity_world_m_per_s2, segment.mass_kg);
    const lever = subtract(segment.center_of_mass_world_m, reference);
    return { segment_id: segment.segment_id, mass_kg: segment.mass_kg, gravity_force_newtons: force,
      torque_about_reference_newton_meters: cross(lever, force) };
  });
  if (!Number.isFinite(totalMass) || totalMass > 10000) throw new Error("人体总质量必须为有限且不超过10000千克的数值");
  const center = scale(weightedPosition, 1 / totalMass);
  const totalForce = segmentResults.reduce((sum, item) => add(sum, item.gravity_force_newtons), { x: 0, y: 0, z: 0 });
  const totalTorque = segmentResults.reduce((sum, item) => add(sum, item.torque_about_reference_newton_meters), { x: 0, y: 0, z: 0 });
  return { total_mass_kg: totalMass, whole_body_center_of_mass_world_m: center, total_gravity_force_newtons: totalForce,
    total_gravity_torque_about_reference_newton_meters: totalTorque, segment_results: segmentResults, model_status: "sandbox_estimate",
    assumptions: ["各身体分段被近似为质量集中于输入质心的点质量，未计算分段转动惯量。",
      "所有质心、参考点和重力向量必须处于同一世界坐标系，位置单位为米，质量单位为千克。",
      "质量与质心必须来自经过审核的人体参数或用户指定模型；本模块不根据身高、外观或分段名称猜测。",
      "仅计算重力载荷，不包含地面反力、碰撞、肌肉动态、软组织形变或全身多体约束。",
      "结果仅用于沙盒研究，不可直接用于真实人体、外骨骼或医疗设备控制。"] };
}