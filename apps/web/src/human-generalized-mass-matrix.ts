export type WorldInertiaTensor = { xx:number; xy:number; xz:number; yy:number; yz:number; zz:number };
export type GeneralizedBodyJacobianInput = {
  body_id:string;
  mass_kg:number;
  inertia_world_kg_m2:WorldInertiaTensor;
  /** 世界坐标线速度雅可比，形状为 3 × n。 */
  linear_jacobian_world:number[][];
  /** 世界坐标角速度雅可比，形状为 3 × n。 */
  angular_jacobian_world:number[][];
};

function validateInertia(i:WorldInertiaTensor,label:string):void {
  const values=[i.xx,i.xy,i.xz,i.yy,i.yz,i.zz];
  if(values.some(value=>!Number.isFinite(value)||Math.abs(value)>1e8)) throw new Error(`${label}必须由有限且有界的数值组成`);
  const minor2=i.xx*i.yy-i.xy*i.xy;
  const determinant=i.xx*(i.yy*i.zz-i.yz*i.yz)-i.xy*(i.xy*i.zz-i.xz*i.yz)+i.xz*(i.xy*i.yz-i.xz*i.yy);
  if(i.xx<=0||minor2<=1e-12||determinant<=1e-12) throw new Error(`${label}必须对称正定`);
}

function validateJacobian(matrix:number[][],dimension:number,label:string):void {
  if(!Array.isArray(matrix)||matrix.length!==3||matrix.some(row=>!Array.isArray(row)||row.length!==dimension)){
    throw new Error(`${label}必须是3×广义坐标维度的矩阵`);
  }
  matrix.forEach((row,r)=>row.forEach((value,c)=>{
    if(!Number.isFinite(value)||Math.abs(value)>1e6) throw new Error(`${label}第${r}行第${c}列必须是有限且有界的数值`);
  }));
}

/**
 * 按 M(q)=Σ[m JvᵀJv + Jwᵀ I_world Jw] 装配广义质量矩阵。
 * 需要上层提供每个刚体当前姿态下的世界惯性张量及世界坐标运动雅可比。
 */
export function assembleGeneralizedMassMatrix(bodies:GeneralizedBodyJacobianInput[],generalizedDimension:number) {
  if(!Array.isArray(bodies)||bodies.length===0||bodies.length>512) throw new Error("参与装配的刚体数量必须在1到512之间");
  if(!Number.isInteger(generalizedDimension)||generalizedDimension<1||generalizedDimension>512) throw new Error("广义坐标维度必须在1到512之间");
  const ids=new Set<string>();
  const matrix=Array.from({length:generalizedDimension},()=>Array(generalizedDimension).fill(0));
  for(const body of bodies){
    if(!body.body_id?.trim()||ids.has(body.body_id)) throw new Error("刚体标识不能为空且必须唯一");
    ids.add(body.body_id);
    if(!Number.isFinite(body.mass_kg)||body.mass_kg<=0||body.mass_kg>10000) throw new Error(`刚体${body.body_id}的质量必须大于0且不超过10000千克`);
    validateInertia(body.inertia_world_kg_m2,`刚体${body.body_id}的世界惯性张量`);
    validateJacobian(body.linear_jacobian_world,generalizedDimension,`刚体${body.body_id}的线速度雅可比`);
    validateJacobian(body.angular_jacobian_world,generalizedDimension,`刚体${body.body_id}的角速度雅可比`);
    const inertia=body.inertia_world_kg_m2;
    const inertiaTimesAngular=Array.from({length:generalizedDimension},(_,row)=>Array.from({length:generalizedDimension},(_,column)=>{
      const j=body.angular_jacobian_world;
      const iTimesColumn=[
        inertia.xx*j[0][column]+inertia.xy*j[1][column]+inertia.xz*j[2][column],
        inertia.xy*j[0][column]+inertia.yy*j[1][column]+inertia.yz*j[2][column],
        inertia.xz*j[0][column]+inertia.yz*j[1][column]+inertia.zz*j[2][column]
      ];
      return j[0][row]*iTimesColumn[0]+j[1][row]*iTimesColumn[1]+j[2][row]*iTimesColumn[2];
    }));
    for(let row=0;row<generalizedDimension;row++){
      for(let column=0;column<generalizedDimension;column++){
        const linear=body.mass_kg*(
          body.linear_jacobian_world[0][row]*body.linear_jacobian_world[0][column]+
          body.linear_jacobian_world[1][row]*body.linear_jacobian_world[1][column]+
          body.linear_jacobian_world[2][row]*body.linear_jacobian_world[2][column]
        );
        matrix[row][column]+=linear+inertiaTimesAngular[row][column];
      }
    }
  }
  for(let row=0;row<generalizedDimension;row++){
    for(let column=row+1;column<generalizedDimension;column++){
      const symmetric=(matrix[row][column]+matrix[column][row])/2;
      matrix[row][column]=symmetric;
      matrix[column][row]=symmetric;
    }
  }
  return {
    mass_matrix_kg_m2:matrix,
    generalized_dimension:generalizedDimension,
    contributing_body_count:bodies.length,
    model_status:"sandbox_estimate" as const,
    assumptions:[
      "按每个刚体的平动与转动动能二次型装配 M(q)=Σ[m JvᵀJv + Jwᵀ I_world Jw]。",
      "线速度与角速度雅可比必须描述同一广义坐标顺序，并处于世界坐标系。",
      "世界惯性张量必须是当前姿态下、关于刚体质心的对称正定张量。",
      "本函数不自动生成运动学雅可比、不估算人体分段质量或惯性，也不处理质心偏置与柔性组织。",
      "约束、重力、科氏/离心项及执行器广义力需由上层模型独立计算。",
      "仅用于沙盒研究，不可直接用于真实人体、外骨骼或医疗设备控制。"
    ]
  };
}
