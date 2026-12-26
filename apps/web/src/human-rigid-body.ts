export type Vector3 = { x: number; y: number; z: number };
export type Quaternion = { x: number; y: number; z: number; w: number };
export type InertiaTensorWorld = { xx: number; xy: number; xz: number; yy: number; yz: number; zz: number };
export type RigidBodyParameters = { mass_kg: number; inertia_tensor_world_kg_m2: InertiaTensorWorld };
export type RigidBodyState = { position_world_m: Vector3; velocity_world_m_per_s: Vector3; orientation_world: Quaternion; angular_velocity_world_rad_per_s: Vector3 };
export type RigidBodyInput = { force_world_newtons: Vector3; torque_world_newton_meters: Vector3; elapsed_seconds: number };

function checkVector(v: Vector3, label: string): void {
  for (const [axis, value] of Object.entries(v)) if (!Number.isFinite(value) || Math.abs(value) > 1e6) throw new Error(`${label}的${axis}分量必须是有限且有界的数值`);
}
function multiplyInertia(i: InertiaTensorWorld, v: Vector3): Vector3 {
  return { x: i.xx * v.x + i.xy * v.y + i.xz * v.z, y: i.xy * v.x + i.yy * v.y + i.yz * v.z, z: i.xz * v.x + i.yz * v.y + i.zz * v.z };
}
function inverseInertiaMultiply(i: InertiaTensorWorld, v: Vector3): Vector3 {
  const a=i.xx,b=i.xy,c=i.xz,d=i.yy,e=i.yz,f=i.zz;
  const A=d*f-e*e, B=c*e-b*f, C=b*e-c*d, D=a*f-c*c, E=b*c-a*e, F=a*d-b*b;
  const det=a*A+b*B+c*C;
  if (!Number.isFinite(det) || det <= 1e-12) throw new Error("世界坐标惯性张量必须正定且可逆");
  return { x:(A*v.x+B*v.y+C*v.z)/det, y:(B*v.x+D*v.y+E*v.z)/det, z:(C*v.x+E*v.y+F*v.z)/det };
}
function cross(a: Vector3,b: Vector3): Vector3 { return {x:a.y*b.z-a.z*b.y,y:a.z*b.x-a.x*b.z,z:a.x*b.y-a.y*b.x}; }
function normalizeQuaternion(q: Quaternion): Quaternion {
  const n=Math.hypot(q.x,q.y,q.z,q.w);
  if (!Number.isFinite(n) || n < 1e-10) throw new Error("刚体姿态四元数长度必须大于零");
  return {x:q.x/n,y:q.y/n,z:q.z/n,w:q.w/n};
}
function integrateWorldQuaternion(q: Quaternion, omega: Vector3, dt: number): Quaternion {
  const derivative = { x: 0.5*(omega.x*q.w + omega.y*q.z - omega.z*q.y),
    y: 0.5*(-omega.x*q.z + omega.y*q.w + omega.z*q.x),
    z: 0.5*(omega.x*q.y - omega.y*q.x + omega.z*q.w),
    w: -0.5*(omega.x*q.x + omega.y*q.y + omega.z*q.z) };
  return normalizeQuaternion({x:q.x+derivative.x*dt,y:q.y+derivative.y*dt,z:q.z+derivative.z*dt,w:q.w+derivative.w*dt});
}

/** One bounded semi-implicit Euler step for a free rigid body with a world-frame inertia tensor. */
export function stepHumanRigidBody(parameters: RigidBodyParameters, state: RigidBodyState, input: RigidBodyInput) {
  if (!Number.isFinite(parameters.mass_kg) || parameters.mass_kg <= 0 || parameters.mass_kg > 10000) throw new Error("刚体质量必须大于0且不超过10000千克");
  const i=parameters.inertia_tensor_world_kg_m2;
  for (const [key,value] of Object.entries(i)) if (!Number.isFinite(value) || Math.abs(value)>1e8) throw new Error(`惯性张量 ${key} 必须是有限且有界的数值`);
  if (i.xx<=0 || i.xx*i.yy-i.xy*i.xy<=1e-12 || i.xx*(i.yy*i.zz-i.yz*i.yz)-i.xy*(i.xy*i.zz-i.xz*i.yz)+i.xz*(i.xy*i.yz-i.xz*i.yy)<=1e-12) throw new Error("世界坐标惯性张量必须正定且可逆");
  checkVector(state.position_world_m,"刚体位置"); checkVector(state.velocity_world_m_per_s,"刚体线速度");
  checkVector(state.angular_velocity_world_rad_per_s,"刚体角速度"); checkVector(input.force_world_newtons,"外力"); checkVector(input.torque_world_newton_meters,"外力矩");
  if (!Number.isFinite(input.elapsed_seconds) || input.elapsed_seconds<0.0001 || input.elapsed_seconds>0.02) throw new Error("刚体模拟时间步长必须在 0.0001 到 0.02 秒之间");
  const q=normalizeQuaternion(state.orientation_world);
  const angularMomentum=multiplyInertia(i,state.angular_velocity_world_rad_per_s);
  const gyroscopic=cross(state.angular_velocity_world_rad_per_s,angularMomentum);
  const correctedTorque={x:input.torque_world_newton_meters.x-gyroscopic.x,y:input.torque_world_newton_meters.y-gyroscopic.y,z:input.torque_world_newton_meters.z-gyroscopic.z};
  const angularAcceleration=inverseInertiaMultiply(i,correctedTorque);
  const nextAngularVelocity={x:state.angular_velocity_world_rad_per_s.x+angularAcceleration.x*input.elapsed_seconds,y:state.angular_velocity_world_rad_per_s.y+angularAcceleration.y*input.elapsed_seconds,z:state.angular_velocity_world_rad_per_s.z+angularAcceleration.z*input.elapsed_seconds};
  const linearAcceleration={x:input.force_world_newtons.x/parameters.mass_kg,y:input.force_world_newtons.y/parameters.mass_kg,z:input.force_world_newtons.z/parameters.mass_kg};
  const nextVelocity={x:state.velocity_world_m_per_s.x+linearAcceleration.x*input.elapsed_seconds,y:state.velocity_world_m_per_s.y+linearAcceleration.y*input.elapsed_seconds,z:state.velocity_world_m_per_s.z+linearAcceleration.z*input.elapsed_seconds};
  const nextPosition={x:state.position_world_m.x+nextVelocity.x*input.elapsed_seconds,y:state.position_world_m.y+nextVelocity.y*input.elapsed_seconds,z:state.position_world_m.z+nextVelocity.z*input.elapsed_seconds};
  return { next_state:{position_world_m:nextPosition,velocity_world_m_per_s:nextVelocity,orientation_world:integrateWorldQuaternion(q,nextAngularVelocity,input.elapsed_seconds),angular_velocity_world_rad_per_s:nextAngularVelocity},
    linear_acceleration_world_m_per_s2:linearAcceleration,angular_acceleration_world_rad_per_s2:angularAcceleration,
    angular_momentum_world_kg_m2_per_s:angularMomentum,gyroscopic_torque_world_newton_meters:gyroscopic,model_status:"sandbox_estimate" as const,
    assumptions:["惯性张量必须为当前姿态下的世界坐标张量，且对称正定；本模块不自动执行局部到世界坐标的张量旋转。",
      "使用刚体 Euler 方程并包含陀螺项 omega × (I omega)，外力与外力矩在单步内视为常量。",
      "使用半隐式 Euler 更新平移，并以归一化四元数积分姿态。",
      "不包含关节约束、碰撞、接触、摩擦、软组织或多个刚体间的约束求解。",
      "仅用于沙盒研究，不可直接用于真实人体、外骨骼或医疗设备控制。"]};
}