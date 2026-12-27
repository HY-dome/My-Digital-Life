import type { Vector3 } from "./human-rigid-body-transform";

export type HumanGroundContactParameters={
  ground_point_world_m:Vector3;
  ground_normal_world:Vector3;
  normal_stiffness_newtons_per_meter:number;
  normal_damping_newton_seconds_per_meter:number;
  friction_coefficient:number;
  tangential_damping_newton_seconds_per_meter:number;
};
export type HumanGroundContactPoint={
  contact_id:string;
  segment_id:string;
  point_world_m:Vector3;
  previous_point_world_m?:Vector3;
};
function vector(v:Vector3,label:string){for(const [axis,value] of Object.entries(v))if(!Number.isFinite(value)||Math.abs(value)>1e4)throw new Error(`${label}的${axis}分量必须是有限且有界的数值`);}
function dot(a:Vector3,b:Vector3){return a.x*b.x+a.y*b.y+a.z*b.z;}
function subtract(a:Vector3,b:Vector3):Vector3{return{x:a.x-b.x,y:a.y-b.y,z:a.z-b.z};}
function scale(v:Vector3,s:number):Vector3{return{x:v.x*s,y:v.y*s,z:v.z*s};}
function add(a:Vector3,b:Vector3):Vector3{return{x:a.x+b.x,y:a.y+b.y,z:a.z+b.z};}

/** Penalty-based unilateral plane contact with viscous normal damping and Coulomb-bounded tangential friction. */
export function evaluateHumanGroundContacts(parameters:HumanGroundContactParameters,points:HumanGroundContactPoint[],elapsedSeconds:number){
  vector(parameters.ground_point_world_m,"地面参考点");vector(parameters.ground_normal_world,"地面法线");
  const normalLength=Math.hypot(parameters.ground_normal_world.x,parameters.ground_normal_world.y,parameters.ground_normal_world.z);
  if(!Number.isFinite(normalLength)||normalLength<1e-8)throw new Error("地面法线必须是有限且非零向量");
  const normal=scale(parameters.ground_normal_world,1/normalLength);
  if(!Number.isFinite(elapsedSeconds)||elapsedSeconds<0.0001||elapsedSeconds>0.05)throw new Error("地面接触时间步长必须在0.0001到0.05秒之间");
  const bounded=(v:number,min:number,max:number,label:string)=>{if(!Number.isFinite(v)||v<min||v>max)throw new Error(`${label}必须在${min}到${max}之间`);};
  bounded(parameters.normal_stiffness_newtons_per_meter,0,1e7,"法向接触刚度");
  bounded(parameters.normal_damping_newton_seconds_per_meter,0,1e6,"法向接触阻尼");
  bounded(parameters.friction_coefficient,0,3,"接触摩擦系数");
  bounded(parameters.tangential_damping_newton_seconds_per_meter,0,1e6,"切向接触阻尼");
  const ids=points.map(point=>point.contact_id);
  if(ids.some(id=>!id.trim())||new Set(ids).size!==ids.length)throw new Error("地面接触点标识不能为空或重复");
  const contacts=points.map(point=>{
    if(!point.segment_id.trim())throw new Error("地面接触点必须绑定骨骼段");
    vector(point.point_world_m,"当前接触点");
    if(point.previous_point_world_m)vector(point.previous_point_world_m,"上一帧接触点");
    const offset=subtract(point.point_world_m,parameters.ground_point_world_m);
    const signedDistance=dot(offset,normal),penetration=Math.max(0,-signedDistance);
    const velocity=point.previous_point_world_m?scale(subtract(point.point_world_m,point.previous_point_world_m),1/elapsedSeconds):{x:0,y:0,z:0};
    const normalVelocity=dot(velocity,normal);
    const normalForce=Math.max(0,parameters.normal_stiffness_newtons_per_meter*penetration-parameters.normal_damping_newton_seconds_per_meter*normalVelocity);
    const tangentialVelocity=subtract(velocity,scale(normal,normalVelocity));
    const tangentialSpeed=Math.hypot(tangentialVelocity.x,tangentialVelocity.y,tangentialVelocity.z);
    const frictionLimit=parameters.friction_coefficient*normalForce;
    const frictionMagnitude=Math.min(frictionLimit,parameters.tangential_damping_newton_seconds_per_meter*tangentialSpeed);
    const frictionForce=tangentialSpeed>1e-10?scale(tangentialVelocity,-frictionMagnitude/tangentialSpeed):{x:0,y:0,z:0};
    const contactActive=penetration>0&&normalForce>0;
    const sliding=contactActive&&tangentialSpeed>0.01;
    const normalForceVector=scale(normal,normalForce),force=add(normalForceVector,frictionForce);
    return {contact_id:point.contact_id,segment_id:point.segment_id,point_world_m:{...point.point_world_m},penetration_m:penetration,
      point_velocity_world_m_s:velocity,tangential_speed_m_s:tangentialSpeed,normal_force_newtons:normalForce,
      friction_force_world_newtons:frictionForce,friction_limit_newtons:frictionLimit,
      friction_utilization_ratio:frictionLimit>1e-10?frictionMagnitude/frictionLimit:0,
      force_world_newtons:force,contact_active:contactActive,sliding,
      assumptions:["地面为无限刚性平面，法线在单个时间步内固定。","法向采用线性罚函数刚度与粘性阻尼，法向力不允许拉力。","切向摩擦采用速度阻尼并由库仑上限μN截断；未求解静摩擦锥内的粘着约束。","滑动标记表示接触点切向速度超过0.01米/秒的运动学观测，不代表已求解真实粘滑转换。","接触点速度由相邻帧位置差分估算；首帧无历史时速度置零。"]};
  });
  const total=contacts.reduce((sum,item)=>add(sum,item.force_world_newtons),{x:0,y:0,z:0});
  return {contacts,total_ground_reaction_force_world_newtons:total,model_status:"sandbox_estimate" as const,
    assumptions:["这是罚函数接触近似，不是互补约束或冲量级刚性接触求解器。","未包含足底压力分布、软组织变形、滚动接触、多个接触点间的足底结构耦合或真实人体校准。","刚度过大可能导致显式时间步数值不稳定；应通过时间步收敛性测试选择参数。","仅用于数值沙盒，不得用于现实人体、外骨骼或医疗设备控制。"]};
}