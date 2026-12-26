import { rotateInertiaTensorToWorld, type Quaternion, type SymmetricInertiaTensor, type Vector3 } from "./human-rigid-body-transform";

export type AngularDynamicsInput = {
  orientation_world:Quaternion;
  angular_velocity_world_rad_s:Vector3;
  torque_world_nm:Vector3;
  inertia_local_kg_m2:SymmetricInertiaTensor;
  elapsed_seconds:number;
};

function finiteVector(v:Vector3,label:string):void {
  for(const [axis,value] of Object.entries(v)) if(!Number.isFinite(value)||Math.abs(value)>1e6) throw new Error(`${label}的${axis}分量必须是有限且有界的数值`);
}
function norm(v:Vector3):number { return Math.hypot(v.x,v.y,v.z); }
function cross(a:Vector3,b:Vector3):Vector3 { return {x:a.y*b.z-a.z*b.y,y:a.z*b.x-a.x*b.z,z:a.x*b.y-a.y*b.x}; }
function dot(a:Vector3,b:Vector3):number { return a.x*b.x+a.y*b.y+a.z*b.z; }
function multiplyTensor(i:SymmetricInertiaTensor,v:Vector3):Vector3 {
  return {x:i.xx*v.x+i.xy*v.y+i.xz*v.z,y:i.xy*v.x+i.yy*v.y+i.yz*v.z,z:i.xz*v.x+i.yz*v.y+i.zz*v.z};
}
function solvePositiveDefinite(i:SymmetricInertiaTensor,b:Vector3):Vector3 {
  const c00=i.yy*i.zz-i.yz*i.yz,c01=i.xz*i.yz-i.xy*i.zz,c02=i.xy*i.yz-i.xz*i.yy;
  const c11=i.xx*i.zz-i.xz*i.xz,c12=i.xy*i.xz-i.xx*i.yz,c22=i.xx*i.yy-i.xy*i.xy;
  const determinant=i.xx*c00+i.xy*c01+i.xz*c02;
  if(!Number.isFinite(determinant)||determinant<=1e-12) throw new Error("世界惯性张量必须可逆且正定");
  return {x:(c00*b.x+c01*b.y+c02*b.z)/determinant,y:(c01*b.x+c11*b.y+c12*b.z)/determinant,z:(c02*b.x+c12*b.y+c22*b.z)/determinant};
}
function normalize(q:Quaternion):Quaternion {
  const n=Math.hypot(q.x,q.y,q.z,q.w);
  if(!Number.isFinite(n)||n<1e-10) throw new Error("姿态四元数必须是有限且非零的向量");
  return {x:q.x/n,y:q.y/n,z:q.z/n,w:q.w/n};
}
function multiplyQuaternion(a:Quaternion,b:Quaternion):Quaternion {
  return normalize({x:a.w*b.x+a.x*b.w+a.y*b.z-a.z*b.y,y:a.w*b.y-a.x*b.z+a.y*b.w+a.z*b.x,
    z:a.w*b.z+a.x*b.y-a.y*b.x+a.z*b.w,w:a.w*b.w-a.x*b.x-a.y*b.y-a.z*b.z});
}
function deltaQuaternion(omega:Vector3,dt:number):Quaternion {
  const speed=norm(omega);
  if(speed<1e-12) return {x:0,y:0,z:0,w:1};
  const half=speed*dt/2,scale=Math.sin(half)/speed;
  return normalize({x:omega.x*scale,y:omega.y*scale,z:omega.z*scale,w:Math.cos(half)});
}

/** Semi-implicit Euler integration of Euler rigid-body rotation equations in world coordinates. */
export function integrateRigidBodyAngularDynamics(input:AngularDynamicsInput) {
  if(!Number.isFinite(input.elapsed_seconds)||input.elapsed_seconds<0.0001||input.elapsed_seconds>0.02) throw new Error("角动力学时间步长必须在0.0001到0.02秒之间");
  finiteVector(input.angular_velocity_world_rad_s,"角速度"); finiteVector(input.torque_world_nm,"外力矩");
  const orientation=normalize(input.orientation_world);
  const inertiaWorld=rotateInertiaTensorToWorld(input.inertia_local_kg_m2,orientation);
  const angularMomentumBefore=multiplyTensor(inertiaWorld,input.angular_velocity_world_rad_s);
  const gyroscopicTorque=cross(input.angular_velocity_world_rad_s,angularMomentumBefore);
  const netTorque={x:input.torque_world_nm.x-gyroscopicTorque.x,y:input.torque_world_nm.y-gyroscopicTorque.y,z:input.torque_world_nm.z-gyroscopicTorque.z};
  const angularAcceleration=solvePositiveDefinite(inertiaWorld,netTorque);
  const angularVelocity={x:input.angular_velocity_world_rad_s.x+angularAcceleration.x*input.elapsed_seconds,
    y:input.angular_velocity_world_rad_s.y+angularAcceleration.y*input.elapsed_seconds,
    z:input.angular_velocity_world_rad_s.z+angularAcceleration.z*input.elapsed_seconds};
  if(norm(angularVelocity)>1e4) throw new Error("积分后的角速度超过沙盒安全上限");
  const orientationNext=multiplyQuaternion(deltaQuaternion(angularVelocity,input.elapsed_seconds),orientation);
  const inertiaNext=rotateInertiaTensorToWorld(input.inertia_local_kg_m2,orientationNext);
  const angularMomentumAfter=multiplyTensor(inertiaNext,angularVelocity);
  const rotationalKineticEnergy=0.5*dot(angularVelocity,angularMomentumAfter);
  return {orientation_world:orientationNext,angular_velocity_world_rad_s:angularVelocity,
    angular_acceleration_world_rad_s2:angularAcceleration,angular_momentum_before_world_kg_m2_s:angularMomentumBefore,
    angular_momentum_after_world_kg_m2_s:angularMomentumAfter,gyroscopic_torque_world_nm:gyroscopicTorque,
    rotational_kinetic_energy_j:rotationalKineticEnergy,model_status:"sandbox_estimate" as const,
    assumptions:["使用世界坐标系欧拉刚体旋转方程：I·α = τ - ω×(I·ω)。",
      "采用半隐式欧拉更新角速度，再用世界角速度左乘姿态四元数。",
      "局部惯性张量假设为质心处的对称正定张量；未建模平移-旋转耦合。",
      "不包含关节约束冲量、碰撞接触、肌肉执行器或软组织阻尼。",
      "仅用于数值沙盒研究，不可直接用于真实人体或设备控制。"]};
}