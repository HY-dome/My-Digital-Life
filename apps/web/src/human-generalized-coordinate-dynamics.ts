export type GeneralizedCoordinateDynamicsInput = {
  /** 对称正定的广义质量矩阵；必须与广义坐标顺序一致。 */
  mass_matrix_kg_m2: number[][];
  /** 已扣除偏置项后的净广义力/广义力矩向量，单位须与坐标定义一致。 */
  net_generalized_force: number[];
  generalized_position: number[];
  generalized_velocity_per_second: number[];
  elapsed_seconds: number;
};

function validateVector(values:number[],label:string,limit=1e6):void {
  if(!Array.isArray(values)||values.length===0||values.length>512) throw new Error(`${label}维度必须在1到512之间`);
  values.forEach((value,index)=>{
    if(!Number.isFinite(value)||Math.abs(value)>limit) throw new Error(`${label}第${index}项必须是有限且有界的数值`);
  });
}

/** Cholesky 分解并回代；不对非对称或非正定质量矩阵做静默修补。 */
function solveSymmetricPositiveDefinite(matrix:number[][],rightHandSide:number[]):number[] {
  const n=rightHandSide.length;
  if(!Array.isArray(matrix)||matrix.length!==n||matrix.some(row=>!Array.isArray(row)||row.length!==n)){
    throw new Error("广义质量矩阵必须是与状态维度一致的方阵");
  }
  const lower=Array.from({length:n},()=>Array(n).fill(0));
  for(let row=0;row<n;row++){
    for(let column=0;column<n;column++){
      const value=matrix[row][column];
      if(!Number.isFinite(value)||Math.abs(value)>1e8) throw new Error("广义质量矩阵必须由有限且有界的数值组成");
      const transposeValue=matrix[column]?.[row];
      if(!Number.isFinite(transposeValue)||Math.abs(value-transposeValue)>1e-10*Math.max(1,Math.abs(value),Math.abs(transposeValue))){
        throw new Error("广义质量矩阵必须对称");
      }
    }
  }
  for(let row=0;row<n;row++){
    for(let column=0;column<=row;column++){
      let sum=matrix[row][column];
      for(let k=0;k<column;k++) sum-=lower[row][k]*lower[column][k];
      if(row===column){
        if(!Number.isFinite(sum)||sum<=1e-12) throw new Error("广义质量矩阵必须正定");
        lower[row][column]=Math.sqrt(sum);
      } else {
        lower[row][column]=sum/lower[column][column];
      }
    }
  }
  const y=Array(n).fill(0);
  for(let row=0;row<n;row++){
    let value=rightHandSide[row];
    for(let k=0;k<row;k++) value-=lower[row][k]*y[k];
    y[row]=value/lower[row][row];
  }
  const solution=Array(n).fill(0);
  for(let row=n-1;row>=0;row--){
    let value=y[row];
    for(let k=row+1;k<n;k++) value-=lower[k][row]*solution[k];
    solution[row]=value/lower[row][row];
  }
  return solution;
}

/**
 * 广义坐标动力学单步内核：M(q) qddot = tau_net。
 * 上层必须提供已装配的质量矩阵，以及已包含重力、科氏/离心、阻尼和约束贡献的净广义力。
 */
export function stepGeneralizedCoordinateDynamics(input:GeneralizedCoordinateDynamicsInput) {
  const dimension=input.generalized_position?.length;
  if(!Number.isInteger(dimension)||dimension<1||dimension>512) throw new Error("广义坐标维度必须在1到512之间");
  if(input.generalized_velocity_per_second?.length!==dimension||input.net_generalized_force?.length!==dimension){
    throw new Error("广义坐标、速度和净广义力的维度必须完全一致");
  }
  validateVector(input.generalized_position,"广义坐标");
  validateVector(input.generalized_velocity_per_second,"广义速度");
  validateVector(input.net_generalized_force,"净广义力",1e8);
  if(!Number.isFinite(input.elapsed_seconds)||input.elapsed_seconds<0.0001||input.elapsed_seconds>0.02){
    throw new Error("广义动力学时间步长必须在0.0001到0.02秒之间");
  }
  const acceleration=solveSymmetricPositiveDefinite(input.mass_matrix_kg_m2,input.net_generalized_force);
  const velocity=input.generalized_velocity_per_second.map((value,index)=>value+acceleration[index]*input.elapsed_seconds);
  if(velocity.some(value=>!Number.isFinite(value)||Math.abs(value)>1e6)) throw new Error("积分后的广义速度超过沙盒安全上限");
  const position=input.generalized_position.map((value,index)=>value+velocity[index]*input.elapsed_seconds);
  if(position.some(value=>!Number.isFinite(value)||Math.abs(value)>1e6)) throw new Error("积分后的广义坐标超过沙盒安全上限");
  const residual=input.mass_matrix_kg_m2.map((row,index)=>row.reduce((sum,value,column)=>sum+value*acceleration[column],0)-input.net_generalized_force[index]);
  return {
    generalized_position:position,
    generalized_velocity_per_second:velocity,
    generalized_acceleration_per_second_squared:acceleration,
    mass_matrix_residual:residual,
    max_absolute_mass_matrix_residual:Math.max(...residual.map(Math.abs)),
    model_status:"sandbox_estimate" as const,
    assumptions:[
      "使用广义质量矩阵方程 M(q) qddot = tau_net，并通过 Cholesky 分解求解。",
      "净广义力必须已由上层扣除重力、科氏/离心、阻尼等偏置项，并纳入所需的执行器与外力贡献。",
      "质量矩阵由调用方装配；本内核不从人体骨骼拓扑、刚体参数或关节雅可比自动生成矩阵。",
      "采用半隐式 Euler 更新广义速度和广义坐标。",
      "本内核不独立求解约束冲量、接触互补条件、摩擦或软组织变形。",
      "仅用于沙盒研究，不可直接用于真实人体、外骨骼或医疗设备控制。"
    ]
  };
}
