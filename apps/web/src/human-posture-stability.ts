import { transformBodyLocalPointToWorld, type Vector3 } from "./human-rigid-body-transform";

export type SegmentMassProperty = { segment_id:string; mass_kg:number; center_of_mass_local_m:Vector3 };
export type SupportPoint = { contact_id:string; point_world_m:Vector3 };
type Point2 = {x:number;y:number};
function dot(a:Vector3,b:Vector3){return a.x*b.x+a.y*b.y+a.z*b.z;}
function add(a:Vector3,b:Vector3):Vector3{return{x:a.x+b.x,y:a.y+b.y,z:a.z+b.z};}
function scale(a:Vector3,s:number):Vector3{return{x:a.x*s,y:a.y*s,z:a.z*s};}
function subtract(a:Vector3,b:Vector3):Vector3{return{x:a.x-b.x,y:a.y-b.y,z:a.z-b.z};}
function cross2(o:Point2,a:Point2,b:Point2){return(a.x-o.x)*(b.y-o.y)-(a.y-o.y)*(b.x-o.x);}
function hull(points:Point2[]):Point2[]{
  const sorted=[...points].sort((a,b)=>a.x-b.x||a.y-b.y);
  if(sorted.length<=1)return sorted;
  const extentX=sorted[sorted.length-1].x-sorted[0].x;
  const extentY=Math.max(...sorted.map(point=>point.y))-Math.min(...sorted.map(point=>point.y));
  const scale=Math.hypot(extentX,extentY);
  const distanceTolerance=Math.max(scale*1e-9,Number.EPSILON*scale*32);
  const crossTolerance=Math.max(scale*scale*1e-10,Number.EPSILON*scale*scale*32);
  const unique=sorted.filter((p,i)=>i===0||Math.hypot(p.x-sorted[i-1].x,p.y-sorted[i-1].y)>distanceTolerance);
  if(unique.length<=2)return unique;
  const lower:Point2[]=[],upper:Point2[]=[];
  for(const p of unique){while(lower.length>=2&&cross2(lower[lower.length-2],lower[lower.length-1],p)<=crossTolerance)lower.pop();lower.push(p);}
  for(const p of [...unique].reverse()){while(upper.length>=2&&cross2(upper[upper.length-2],upper[upper.length-1],p)<=crossTolerance)upper.pop();upper.push(p);}
  lower.pop();upper.pop();return [...lower,...upper];
}
function validateVector(v:Vector3,label:string){if([v.x,v.y,v.z].some(x=>!Number.isFinite(x)||Math.abs(x)>1e5))throw new Error(label+"必须是有限且有界的三维向量");}

/** Estimates whole-body COM and its gravity-line projection against a coplanar convex support polygon. */
export function evaluateHumanPostureStability(input:{
  segment_frames:Array<{segment_id:string;position:Vector3;orientation:{x:number;y:number;z:number;w:number}}>;
  mass_properties:SegmentMassProperty[];
  support_points:SupportPoint[];
  ground_point_world_m:Vector3;
  ground_normal_world:Vector3;
  gravity_direction_world:{x:number;y:number;z:number};
  center_of_mass_velocity_world_mps?:Vector3;
  gravity_magnitude_mps2?:number;
}){
  validateVector(input.ground_point_world_m,"地面参考点");validateVector(input.ground_normal_world,"地面法线");validateVector(input.gravity_direction_world,"重力方向");
  const normalLength=Math.hypot(input.ground_normal_world.x,input.ground_normal_world.y,input.ground_normal_world.z);
  const gravityLength=Math.hypot(input.gravity_direction_world.x,input.gravity_direction_world.y,input.gravity_direction_world.z);
  if(normalLength<1e-9||gravityLength<1e-9)throw new Error("地面法线和重力方向必须非零");
  const normal=scale(input.ground_normal_world,1/normalLength),gravity=scale(input.gravity_direction_world,1/gravityLength);
  const denominator=dot(gravity,normal);
  if(Math.abs(denominator)<1e-6)throw new Error("重力方向与地面平面平行，无法定义质心投影");
  const frameById=new Map(input.segment_frames.map(frame=>[frame.segment_id,frame]));
  const ids=input.mass_properties.map(item=>item.segment_id);
  if(ids.length===0||new Set(ids).size!==ids.length)throw new Error("骨骼段质量属性不能为空且标识必须唯一");
  let totalMass=0,weighted={x:0,y:0,z:0};
  for(const item of input.mass_properties){
    if(!Number.isFinite(item.mass_kg)||item.mass_kg<=0||item.mass_kg>1000)throw new Error("骨骼段质量必须在0到1000千克之间");
    validateVector(item.center_of_mass_local_m,"骨骼段局部质心");
    const frame=frameById.get(item.segment_id);if(!frame)throw new Error("质量属性引用未知骨骼段："+item.segment_id);
    const world=transformBodyLocalPointToWorld(item.center_of_mass_local_m,frame.position,frame.orientation);
    totalMass+=item.mass_kg;weighted=add(weighted,scale(world,item.mass_kg));
  }
  const centerOfMass=scale(weighted,1/totalMass);
  const projectionDistance=dot(subtract(input.ground_point_world_m,centerOfMass),normal)/denominator;
  const projected=add(centerOfMass,scale(gravity,projectionDistance));
  const reference={x:Math.abs(normal.x)<0.8?1:0,y:Math.abs(normal.x)<0.8?0:1,z:0};
  const uRaw={x:normal.y*reference.z-normal.z*reference.y,y:normal.z*reference.x-normal.x*reference.z,z:normal.x*reference.y-normal.y*reference.x};
  const uLength=Math.hypot(uRaw.x,uRaw.y,uRaw.z),u=scale(uRaw,1/uLength);
  const v={x:normal.y*u.z-normal.z*u.y,y:normal.z*u.x-normal.x*u.z,z:normal.x*u.y-normal.y*u.x};
  const origin=input.ground_point_world_m;
  const to2=(point:Vector3):Point2=>{const d=subtract(point,origin);return{x:dot(d,u),y:dot(d,v)};};
  const supportIds=input.support_points.map(point=>point.contact_id);
  if(supportIds.some(id=>typeof id!=="string"||!id.trim())||new Set(supportIds).size!==supportIds.length){
    throw new Error("足底支撑点标识不能为空或重复");
  }
  const polygon=hull(input.support_points.map(point=>{
    validateVector(point.point_world_m,"足底支撑点");
    const signedDistance=dot(subtract(point.point_world_m,input.ground_point_world_m),normal);
    if(Math.abs(signedDistance)>1e-4)throw new Error("足底支撑点必须位于同一地面平面，偏离不得超过0.1毫米");
    return to2(point.point_world_m);
  }));
  const polygonScale=polygon.length>0?Math.hypot(
    Math.max(...polygon.map(point=>point.x))-Math.min(...polygon.map(point=>point.x)),
    Math.max(...polygon.map(point=>point.y))-Math.min(...polygon.map(point=>point.y))
  ):0;
  const marginTolerance=Math.max(polygonScale*1e-9,Number.EPSILON*polygonScale*32);
  const projected2=to2(projected);
  const supportPolygonWorld=polygon.map(p=>add(origin,add(scale(u,p.x),scale(v,p.y))));
  const marginFor=(point:Point2)=>{let margin=Infinity;for(let i=0;i<polygon.length;i++){const a=polygon[i],b=polygon[(i+1)%polygon.length],length=Math.hypot(b.x-a.x,b.y-a.y);margin=Math.min(margin,cross2(a,b,point)/length);}return margin;};
  let dynamic_balance: {capture_point_world_m:Vector3;capture_point_margin_m:number;stability:"inside_capture_region"|"outside_capture_region";natural_frequency_rad_s:number;model:"linear_inverted_pendulum"}|{capture_point_world_m:null;capture_point_margin_m:null;stability:"insufficient_support_geometry"|"invalid_com_height"}|undefined;
  if(input.center_of_mass_velocity_world_mps){
    validateVector(input.center_of_mass_velocity_world_mps,"全身质心速度");
    const gravityMagnitude=input.gravity_magnitude_mps2??9.81;
    if(!Number.isFinite(gravityMagnitude)||gravityMagnitude<=0||gravityMagnitude>100)throw new Error("重力加速度大小必须在0到100米每二次方秒之间");
    const comHeight=dot(subtract(centerOfMass,input.ground_point_world_m),normal);
    const gravityAlignment=dot(gravity,normal);
    if(comHeight<=1e-4||gravityAlignment>=-0.5)dynamic_balance={capture_point_world_m:null,capture_point_margin_m:null,stability:"invalid_com_height"};
    else if(polygon.length<3)dynamic_balance={capture_point_world_m:null,capture_point_margin_m:null,stability:"insufficient_support_geometry"};
    else {
      const normalVelocity=dot(input.center_of_mass_velocity_world_mps,normal);
      const tangentialVelocity=subtract(input.center_of_mass_velocity_world_mps,scale(normal,normalVelocity));
      const naturalFrequency=Math.sqrt(gravityMagnitude/comHeight);
      const capturePoint=add(projected,scale(tangentialVelocity,1/naturalFrequency));
      const captureMargin=marginFor(to2(capturePoint));
      dynamic_balance={capture_point_world_m:capturePoint,capture_point_margin_m:captureMargin,stability:captureMargin>=-marginTolerance?"inside_capture_region":"outside_capture_region",natural_frequency_rad_s:naturalFrequency,model:"linear_inverted_pendulum"};
    }
  }
  if(polygon.length<3){
    return {total_mass_kg:totalMass,center_of_mass_world_m:centerOfMass,projected_center_of_mass_world_m:projected,
      support_polygon_world_m:supportPolygonWorld,
      stability_margin_m:null,stability:"insufficient_support_geometry" as const,dynamic_balance,
      assumptions:["使用各骨骼段集中质量及局部质心近似全身质心。","仅使用地面平面内足底接触点的凸包作为支撑区域。","不足三个非共线支撑点时不推断稳定或不稳定。"]};
  }
  let margin=Infinity;
  for(let i=0;i<polygon.length;i++){
    const a=polygon[i],b=polygon[(i+1)%polygon.length],length=Math.hypot(b.x-a.x,b.y-a.y);
    margin=Math.min(margin,cross2(a,b,projected2)/length);
  }
  return {total_mass_kg:totalMass,center_of_mass_world_m:centerOfMass,projected_center_of_mass_world_m:projected,
    support_polygon_world_m:polygon.map(p=>add(origin,add(scale(u,p.x),scale(v,p.y)))),
    stability_margin_m:margin,stability:margin>=-marginTolerance?"inside_support_polygon" as const:"outside_support_polygon" as const,dynamic_balance,
    assumptions:["稳定裕度为质心重力线投影到支撑多边形边界的最小有符号距离；正值在内，负值在外。","静态稳定裕度是几何判据；可选动态捕获点使用线性倒立摆近似，不包含角动量、可变质心高度、支撑切换延迟或多接触动力学。","集中质量与局部质心必须来自可追溯人体测量或明确标记的假设参数。","该估计不包含全身多体动力学、肌肉控制闭环或真实人体校准，仅用于数值沙盒。"]};
}
