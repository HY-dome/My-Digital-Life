export type Vector3 = { x:number; y:number; z:number };
export type SkeletonParticle = { joint_id:string; position_world_m:Vector3; inverse_mass_per_kg:number };
export type BoneDistanceConstraint = { constraint_id:string; joint_a_id:string; joint_b_id:string; rest_length_m:number; compliance_m_per_newton:number };
export type ConstraintSolveOptions = { elapsed_seconds:number; iterations:number; tolerance_m?:number };

function finiteVector(v:Vector3,label:string):void {
  for(const [axis,value] of Object.entries(v)) if(!Number.isFinite(value)||Math.abs(value)>1e6) throw new Error(`${label}的${axis}分量必须是有限且有界的数值`);
}
function subtract(a:Vector3,b:Vector3):Vector3 { return {x:a.x-b.x,y:a.y-b.y,z:a.z-b.z}; }
function length(v:Vector3):number { return Math.hypot(v.x,v.y,v.z); }

/** XPBD distance-constraint projection for joint anchor particles; this is positional, not a full rigid-body joint solver. */
export function solveSkeletonDistanceConstraints(particles:SkeletonParticle[],constraints:BoneDistanceConstraint[],options:ConstraintSolveOptions) {
  if(particles.length===0||particles.length>512) throw new Error("骨骼粒子数量必须在1到512之间");
  if(constraints.length>1024) throw new Error("骨骼距离约束数量不能超过1024");
  if(!Number.isFinite(options.elapsed_seconds)||options.elapsed_seconds<0.0001||options.elapsed_seconds>0.02) throw new Error("约束求解时间步长必须在0.0001到0.02秒之间");
  if(!Number.isInteger(options.iterations)||options.iterations<1||options.iterations>64) throw new Error("约束迭代次数必须在1到64之间");
  const tolerance=options.tolerance_m??1e-5;
  if(!Number.isFinite(tolerance)||tolerance<1e-9||tolerance>0.01) throw new Error("约束误差容限必须在1e-9到0.01米之间");
  const byId=new Map<string,SkeletonParticle>();
  for(const p of particles){
    if(!p.joint_id.trim()||byId.has(p.joint_id)) throw new Error("骨骼粒子关节标识不能为空且必须唯一");
    finiteVector(p.position_world_m,`关节 ${p.joint_id} 位置`);
    if(!Number.isFinite(p.inverse_mass_per_kg)||p.inverse_mass_per_kg<0||p.inverse_mass_per_kg>1e6) throw new Error(`关节 ${p.joint_id} 的逆质量必须是非负有限值`);
    byId.set(p.joint_id,{...p,position_world_m:{...p.position_world_m}});
  }
  const ids=new Set<string>();
  for(const c of constraints){
    if(!c.constraint_id.trim()||ids.has(c.constraint_id)) throw new Error("约束标识不能为空且必须唯一");
    ids.add(c.constraint_id);
    if(c.joint_a_id===c.joint_b_id||!byId.has(c.joint_a_id)||!byId.has(c.joint_b_id)) throw new Error(`约束 ${c.constraint_id} 引用了无效或相同的关节`);
    if(!Number.isFinite(c.rest_length_m)||c.rest_length_m<0||c.rest_length_m>10) throw new Error(`约束 ${c.constraint_id} 的静止长度必须在0到10米之间`);
    if(!Number.isFinite(c.compliance_m_per_newton)||c.compliance_m_per_newton<0||c.compliance_m_per_newton>1) throw new Error(`约束 ${c.constraint_id} 的柔顺度必须在0到1之间`);
    if(byId.get(c.joint_a_id)!.inverse_mass_per_kg+byId.get(c.joint_b_id)!.inverse_mass_per_kg===0) throw new Error(`约束 ${c.constraint_id} 两端均为固定点，无法修正`);
  }
  const alpha=constraints.map(c=>c.compliance_m_per_newton/(options.elapsed_seconds*options.elapsed_seconds));
  const lambdas=constraints.map(()=>0);
  let maxError=0,iterationsUsed=0;
  for(let iteration=0;iteration<options.iterations;iteration++){
    iterationsUsed=iteration+1;
    maxError=0;
    constraints.forEach((c,index)=>{
      const a=byId.get(c.joint_a_id)!,b=byId.get(c.joint_b_id)!;
      const delta=subtract(b.position_world_m,a.position_world_m),distance=length(delta);
      if(distance<1e-10){ if(c.rest_length_m>tolerance) throw new Error(`约束 ${c.constraint_id} 两端重合，无法确定修正方向`); return; }
      const error=distance-c.rest_length_m; maxError=Math.max(maxError,Math.abs(error));
      if(Math.abs(error)<=tolerance) return;
      const wa=a.inverse_mass_per_kg,wb=b.inverse_mass_per_kg,denominator=wa+wb+alpha[index];
      if(denominator<=0) throw new Error(`约束 ${c.constraint_id} 的有效质量无效`);
      const deltaLambda=(-error-alpha[index]*lambdas[index])/denominator;
      lambdas[index]+=deltaLambda;
      const nx=delta.x/distance,ny=delta.y/distance,nz=delta.z/distance;
      a.position_world_m.x-=wa*deltaLambda*nx; a.position_world_m.y-=wa*deltaLambda*ny; a.position_world_m.z-=wa*deltaLambda*nz;
      b.position_world_m.x+=wb*deltaLambda*nx; b.position_world_m.y+=wb*deltaLambda*ny; b.position_world_m.z+=wb*deltaLambda*nz;
    });
    if(maxError<=tolerance) break;
  }
  const output=particles.map(p=>byId.get(p.joint_id)!);
  const residuals=constraints.map(c=>({constraint_id:c.constraint_id,rest_length_error_m:length(subtract(byId.get(c.joint_b_id)!.position_world_m,byId.get(c.joint_a_id)!.position_world_m))-c.rest_length_m}));
  return {particles:output,iterations_used:iterationsUsed,
    max_absolute_error_m:residuals.reduce((m,r)=>Math.max(m,Math.abs(r.rest_length_error_m)),0),residuals,
    model_status:"sandbox_estimate" as const,assumptions:["使用XPBD距离约束投影，只修正关节锚点位置；不会更新刚体姿态或角速度。",
      "逆质量为0的锚点视为固定点；其他锚点按逆质量分配位置修正。",
      "柔顺度单位为米/牛顿，内部使用柔顺度除以时间步长平方。",
      "不包含旋转约束、关节活动范围、碰撞接触、摩擦或刚体惯性耦合。",
      "仅用于沙盒研究，不可直接用于真实人体或设备控制。"]};
}