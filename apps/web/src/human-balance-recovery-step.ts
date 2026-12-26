import type { Vector3 } from "./human-rigid-body-transform";
export type RecoveryFootSide="left"|"right";
export type RecoveryStepPlanInput={
  capture_point_world_m:Vector3;
  left_foot_world_m:Vector3;
  right_foot_world_m:Vector3;
  support_side:RecoveryFootSide;
  ground_point_world_m:Vector3;
  ground_normal_world:Vector3;
  max_step_distance_m:number;
  min_step_distance_m?:number;
};
function dot(a:Vector3,b:Vector3){return a.x*b.x+a.y*b.y+a.z*b.z;}
function add(a:Vector3,b:Vector3):Vector3{return{x:a.x+b.x,y:a.y+b.y,z:a.z+b.z};}
function subtract(a:Vector3,b:Vector3):Vector3{return{x:a.x-b.x,y:a.y-b.y,z:a.z-b.z};}
function scale(a:Vector3,s:number):Vector3{return{x:a.x*s,y:a.y*s,z:a.z*s};}
function validateVector(v:Vector3,label:string){if([v.x,v.y,v.z].some(n=>!Number.isFinite(n)||Math.abs(n)>1e5))throw new Error(label+"必须是有限且有界的三维向量");}
function projectToGround(point:Vector3,ground:Vector3,normal:Vector3){return subtract(point,scale(normal,dot(subtract(point,ground),normal)));}

/**
 * Creates a bounded, non-actuating recovery foot-placement proposal from a capture point.
 * The caller must provide the currently loaded support side; this function never guesses it.
 */
export function planHumanBalanceRecoveryStep(input:RecoveryStepPlanInput){
  validateVector(input.capture_point_world_m,"动态捕获点");
  validateVector(input.left_foot_world_m,"左脚位置");
  validateVector(input.right_foot_world_m,"右脚位置");
  validateVector(input.ground_point_world_m,"地面参考点");
  validateVector(input.ground_normal_world,"地面法线");
  const normalLength=Math.hypot(input.ground_normal_world.x,input.ground_normal_world.y,input.ground_normal_world.z);
  if(normalLength<1e-9)throw new Error("地面法线必须非零");
  const normal=scale(input.ground_normal_world,1/normalLength);
  if(input.support_side!=="left"&&input.support_side!=="right")throw new Error("支撑侧必须明确为 left 或 right");
  if(!Number.isFinite(input.max_step_distance_m)||input.max_step_distance_m<=0||input.max_step_distance_m>2)throw new Error("最大迈步距离必须大于0且不超过2米");
  const minDistance=input.min_step_distance_m??0.04;
  if(!Number.isFinite(minDistance)||minDistance<0||minDistance>=input.max_step_distance_m)throw new Error("最小迈步距离必须非负且小于最大迈步距离");
  const swingSide:RecoveryFootSide=input.support_side==="left"?"right":"left";
  const swingFoot=input.support_side==="left"?input.right_foot_world_m:input.left_foot_world_m;
  const capture=projectToGround(input.capture_point_world_m,input.ground_point_world_m,normal);
  const start=projectToGround(swingFoot,input.ground_point_world_m,normal);
  const delta=subtract(capture,start);
  const distance=Math.hypot(delta.x,delta.y,delta.z);
  if(distance<minDistance)return {status:"no_step_needed" as const,swing_side:swingSide,start_foot_world_m:start,target_foot_world_m:null,requested_distance_m:distance,planned_distance_m:0,unreached_distance_m:distance,execution:"not_executed" as const};
  const plannedDistance=Math.min(distance,input.max_step_distance_m);
  const target=add(start,scale(delta,plannedDistance/distance));
  return {status:distance>input.max_step_distance_m?"bounded_step" as const:"step_targeted" as const,
    swing_side:swingSide,start_foot_world_m:start,target_foot_world_m:target,requested_distance_m:distance,planned_distance_m:plannedDistance,
    unreached_distance_m:Math.max(0,distance-plannedDistance),execution:"not_executed" as const,
    assumptions:["仅按已提供的支撑侧选择另一只脚作为摆动脚，不自动推断支撑侧。","目标是将摆动脚投向地面上的动态捕获点，并按最大迈步距离限幅。","未验证关节活动范围、足部碰撞、障碍物、摩擦锥、肌肉能力或落脚后的新支撑多边形。","该结果是沙盒规划建议，不是动作执行命令；必须由后续轨迹规划、碰撞检查和反馈控制验证。"]};
}
