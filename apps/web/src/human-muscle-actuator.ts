import type { Vector3 } from "./human-rigid-body-transform";

export type MuscleActuatorInput = {
  muscle_id:string;
  origin_world_m:Vector3;
  insertion_world_m:Vector3;
  joint_center_world_m:Vector3;
  activation:number;
  maximum_isometric_force_n:number;
  optimal_fiber_length_m:number;
  current_fiber_length_m:number;
  fiber_velocity_m_s:number;
  maximum_contraction_velocity_m_s:number;
};

function finiteVector(v:Vector3,label:string):void {
  for(const [axis,value] of Object.entries(v)) if(!Number.isFinite(value)||Math.abs(value)>1e4) throw new Error(`${label}的${axis}分量必须是有限且有界的数值`);
}
function subtract(a:Vector3,b:Vector3):Vector3 { return {x:a.x-b.x,y:a.y-b.y,z:a.z-b.z}; }
function cross(a:Vector3,b:Vector3):Vector3 { return {x:a.y*b.z-a.z*b.y,y:a.z*b.x-a.x*b.z,z:a.x*b.y-a.y*b.x}; }
function length(v:Vector3):number { return Math.hypot(v.x,v.y,v.z); }

/** Estimates a bounded Hill-inspired muscle tension and its insertion force/moment arm for sandbox use. */
export function evaluateMuscleActuator(input:MuscleActuatorInput) {
  if(!input.muscle_id.trim()) throw new Error("肌肉标识不能为空");
  finiteVector(input.origin_world_m,"肌肉起点"); finiteVector(input.insertion_world_m,"肌肉止点"); finiteVector(input.joint_center_world_m,"关节中心");
  const scalars=[input.activation,input.maximum_isometric_force_n,input.optimal_fiber_length_m,input.current_fiber_length_m,input.fiber_velocity_m_s,input.maximum_contraction_velocity_m_s];
  if(scalars.some(v=>!Number.isFinite(v))) throw new Error("肌肉参数必须是有限数值");
  if(input.activation<0||input.activation>1) throw new Error("肌肉激活程度必须在0到1之间");
  if(input.maximum_isometric_force_n<0||input.maximum_isometric_force_n>1e5) throw new Error("肌肉最大等长力必须在0到100000牛顿之间");
  if(input.optimal_fiber_length_m<=1e-4||input.optimal_fiber_length_m>2||input.current_fiber_length_m<=1e-4||input.current_fiber_length_m>5) throw new Error("肌纤维长度必须为正且处于沙盒范围内");
  if(Math.abs(input.fiber_velocity_m_s)>10||input.maximum_contraction_velocity_m_s<=1e-4||input.maximum_contraction_velocity_m_s>10) throw new Error("肌纤维速度超出沙盒范围");
  const line=subtract(input.origin_world_m,input.insertion_world_m),muscleLength=length(line);
  if(muscleLength<1e-8) throw new Error("肌肉起点与止点重合，无法确定牵引方向");
  const direction={x:line.x/muscleLength,y:line.y/muscleLength,z:line.z/muscleLength};
  const normalizedLength=input.current_fiber_length_m/input.optimal_fiber_length_m;
  const lengthError=(normalizedLength-1)/0.45;
  const activeForceLength=Math.exp(-(lengthError*lengthError));
  const normalizedVelocity=input.fiber_velocity_m_s/input.maximum_contraction_velocity_m_s;
  const forceVelocity=normalizedVelocity>=0
    ? Math.max(0,Math.min(1.5,(1-normalizedVelocity)/(1+normalizedVelocity/1.5)))
    : Math.min(1.5,(1+0.5*Math.min(-normalizedVelocity,1)));
  const passiveForce=Math.min(3,Math.max(0,Math.expm1(5*(normalizedLength-1))));
  const activeTension=input.maximum_isometric_force_n*input.activation*activeForceLength*forceVelocity;
  const passiveTension=input.maximum_isometric_force_n*0.04*passiveForce;
  const tension=Math.min(1e5,activeTension+passiveTension);
  const insertionForce={x:direction.x*tension,y:direction.y*tension,z:direction.z*tension};
  const momentArm=subtract(input.insertion_world_m,input.joint_center_world_m);
  const jointTorque=cross(momentArm,insertionForce);
  const originForce={x:-insertionForce.x,y:-insertionForce.y,z:-insertionForce.z};
  return {muscle_id:input.muscle_id,muscle_length_m:muscleLength,normalized_fiber_length:normalizedLength,
    active_force_length_factor:activeForceLength,force_velocity_factor:forceVelocity,
    active_tension_n:activeTension,passive_tension_n:passiveTension,tension_n:tension,
    insertion_force_world_n:insertionForce,origin_force_world_n:originForce,
    insertion_moment_arm_world_m:momentArm,joint_torque_world_nm:jointTorque,
    model_status:"sandbox_estimate" as const,
    assumptions:["使用简化 Hill 启发式主动长度-张力、力-速度关系及指数被动张力近似。",
      "肌肉沿起点到止点连线施加拉力，不产生推力；未模拟羽状角、肌腱弹性和肌肉体积。",
      "当前纤维长度与起止点几何长度分别输入，未求解肌腱-肌纤维串联长度兼容。",
      "输出关节力矩仅按止点力和给定关节中心计算；复杂多关节跨越需分别建模。",
      "参数未经过人体实验校准，仅用于沙盒研究，不可用于真实人体或设备控制。"]};
}