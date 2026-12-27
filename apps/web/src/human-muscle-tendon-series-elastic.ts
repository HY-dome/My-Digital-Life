import { evaluateHillMuscleForce, type HillMuscleParameters } from "./human-muscle-force-model";

export type SeriesElasticMuscleParameters = HillMuscleParameters & {
  tendon_slack_length_m:number;
  tendon_strain_at_max_isometric_force:number;
  tendon_curve_shape:number;
};
export type SeriesElasticMuscleInput = {
  parameters:SeriesElasticMuscleParameters;
  musculotendon_length_m:number;
  activation:number;
  previous_fiber_length_m:number;
  elapsed_seconds:number;
};

type EquilibriumPoint={fiberLength:number;tendonLength:number;tendonForce:number;fiberForce:number;residual:number;normalizedVelocity:number;pennation:number};
function finiteRange(value:number,min:number,max:number,label:string){if(!Number.isFinite(value)||value<min||value>max)throw new Error(`${label}必须在${min}到${max}之间`);}
function evaluatePoint(input:SeriesElasticMuscleInput,fiberLength:number):EquilibriumPoint|null{
  const p=input.parameters;
  const sine=p.optimal_fiber_length_m*Math.sin(p.pennation_angle_radians)/fiberLength;
  if(sine<0||sine>=0.98)return null;
  const pennation=Math.sqrt(1-sine*sine);
  const tendonLength=input.musculotendon_length_m-fiberLength*pennation;
  if(tendonLength<=0)return null;
  const strain=Math.max(0,(tendonLength-p.tendon_slack_length_m)/p.tendon_slack_length_m);
  const exponent=p.tendon_curve_shape*strain/p.tendon_strain_at_max_isometric_force;
  const denominator=Math.expm1(p.tendon_curve_shape);
  const normalizedTendonForce=exponent>40?Math.exp(40)/denominator:Math.expm1(exponent)/denominator;
  const tendonForce=p.maximum_isometric_force_newtons*normalizedTendonForce;
  const normalizedLength=fiberLength/p.optimal_fiber_length_m;
  const normalizedVelocity=(input.previous_fiber_length_m-fiberLength)/input.elapsed_seconds/p.optimal_fiber_length_m;
  const fiber=evaluateHillMuscleForce(p,{activation:input.activation,normalized_fiber_length:normalizedLength,normalized_shortening_velocity:normalizedVelocity});
  const projectedFiberForce=fiber.fiber_force_newtons*pennation*p.tendon_force_transmission;
  return {fiberLength,tendonLength,tendonForce,fiberForce:projectedFiberForce,residual:tendonForce-projectedFiberForce,normalizedVelocity,pennation};
}

/** Solves a one-dimensional series-elastic tendon/fiber force equilibrium for sandbox simulation. */
export function solveSeriesElasticMuscle(input:SeriesElasticMuscleInput){
  const p=input.parameters;
  finiteRange(input.musculotendon_length_m,0.001,10,"肌腱-肌肉单元总长度");
  finiteRange(input.activation,0,1,"神经激活比例");
  finiteRange(input.previous_fiber_length_m,p.optimal_fiber_length_m*0.2,p.optimal_fiber_length_m*3,"上一帧肌纤维长度");
  finiteRange(input.elapsed_seconds,0.0001,0.05,"模拟时间步长");
  finiteRange(p.tendon_slack_length_m,0.005,2,"肌腱松弛长度");
  finiteRange(p.tendon_strain_at_max_isometric_force,0.005,0.2,"最大等长肌力对应肌腱应变");
  finiteRange(p.tendon_curve_shape,0.1,10,"肌腱曲线形状");
  const samples:EquilibriumPoint[]=[];
  const velocityBound=4.9*input.elapsed_seconds*p.optimal_fiber_length_m;
  const lower=Math.max(p.optimal_fiber_length_m*0.3,input.previous_fiber_length_m-velocityBound);
  const upper=Math.min(p.optimal_fiber_length_m*2.5,input.previous_fiber_length_m+velocityBound);
  if(lower>upper)throw new Error("当前时间步与Hill速度范围内不存在可搜索的肌纤维长度区间");
  for(let i=0;i<=240;i++){const point=evaluatePoint(input,lower+(upper-lower)*i/240);if(point)samples.push(point);}
  const brackets:Array<[EquilibriumPoint,EquilibriumPoint]>=[];
  for(let i=1;i<samples.length;i++){const a=samples[i-1],b=samples[i];if(a.residual===0||b.residual===0||Math.sign(a.residual)!==Math.sign(b.residual))brackets.push([a,b]);}
  if(brackets.length===0)throw new Error("当前肌腱-肌纤维长度、激活和历史状态下不存在可括定的串联弹性力平衡解");
  brackets.sort((a,b)=>Math.abs((a[0].fiberLength+a[1].fiberLength)/2-input.previous_fiber_length_m)-Math.abs((b[0].fiberLength+b[1].fiberLength)/2-input.previous_fiber_length_m));
  let [left,right]=brackets[0],best= Math.abs(left.residual)<Math.abs(right.residual)?left:right,iterations=0;
  for(;iterations<80;iterations++){
    const mid=evaluatePoint(input,(left.fiberLength+right.fiberLength)/2);
    if(!mid)throw new Error("串联弹性求解过程中出现无效肌纤维几何");
    best=mid;
    if(Math.abs(mid.residual)<=Math.max(1e-5,p.maximum_isometric_force_newtons*1e-7))break;
    if(Math.sign(mid.residual)===Math.sign(left.residual))left=mid;else right=mid;
  }
  if(Math.abs(best.residual)>Math.max(1e-3,p.maximum_isometric_force_newtons*1e-5))throw new Error("串联弹性力平衡迭代未达到容差");
  return {fiber_length_m:best.fiberLength,tendon_length_m:best.tendonLength,
    fiber_length_rate_m_s:(best.fiberLength-input.previous_fiber_length_m)/input.elapsed_seconds,
    normalized_fiber_length:best.fiberLength/p.optimal_fiber_length_m,
    normalized_shortening_velocity:best.normalizedVelocity,
    pennation_projection:best.pennation,tendon_force_newtons:best.tendonForce,
    projected_fiber_force_newtons:best.fiberForce,equilibrium_residual_newtons:best.residual,
    iterations:iterations+1,model_status:"sandbox_estimate" as const,
    assumptions:["使用恒定肌肉体积近似，由最适纤维长度与静息羽状角估算当前羽状角。",
      "肌腱采用指数型单轴力-应变曲线，最大等长肌力对应应变由参数给定。",
      "通过一维括区与二分法求解肌腱张力等于投影肌纤维张力；不收敛或无根时明确失败，不伪造结果。",
      "纤维力使用现有Hill型近似，归一化速度按每秒最适纤维长度变化量输入。",
      "未模拟肌腱滞回、粘弹性、腱膜、肌束异质性、横向体积变化或个体校准；仅用于数值沙盒。"]};
}

export type TendonPathCandidate =
  | {status:"discrete_mesh_edge_candidate"|"continuous_face_corridor_candidate";path_points_m:readonly (readonly number[])[]}
  | {status:"generated_corridor_path_candidate";search_complete?:boolean;selected_candidate:{status:"continuous_face_corridor_candidate";path_points_m:readonly (readonly number[])[]}};

/** 将肌腱路径几何量与串联弹性肌肉模型并列耦合。
 * 路径长度不是整个肌腱—肌肉单元长度；总长度必须由 input.musculotendon_length_m 明确提供。
 * 只接受明确成功的几何候选；不把失败报告或缺失路径转换成默认长度。
 */
export function solveSeriesElasticMuscleFromTendonPath(
  input:SeriesElasticMuscleInput,
  candidate:TendonPathCandidate,
){
  let geometry:{status:string;path_points_m:readonly (readonly number[])[]};
  let searchComplete:boolean|null=null;
  if(candidate.status==="generated_corridor_path_candidate"){
    geometry=candidate.selected_candidate;
    searchComplete=candidate.search_complete===true;
  }else if(candidate.status==="discrete_mesh_edge_candidate"||candidate.status==="continuous_face_corridor_candidate"){
    geometry=candidate;
  }else{
    throw new Error("肌腱路径候选状态不受支持");
  }
  if(!Array.isArray(geometry.path_points_m)||geometry.path_points_m.length<2||geometry.path_points_m.length>512){
    throw new Error("肌腱路径必须包含 2 到 512 个三维点");
  }
  const points=geometry.path_points_m.map((point,index)=>{
    if(!Array.isArray(point)||point.length!==3||point.some(value=>typeof value!=="number"||!Number.isFinite(value))){
      throw new Error(`肌腱路径第 ${index+1} 个点必须包含三个有限数值`);
    }
    return point;
  });
  let pathLength=0;
  for(let index=1;index<points.length;index++){
    const dx=points[index][0]-points[index-1][0];
    const dy=points[index][1]-points[index-1][1];
    const dz=points[index][2]-points[index-1][2];
    pathLength+=Math.hypot(dx,dy,dz);
  }
  finiteRange(pathLength,0.001,10,"肌腱路径总长度");
  const equilibrium=solveSeriesElasticMuscle(input);
  return {
    ...equilibrium,
    musculotendon_path_length_m:pathLength,
    tendon_path_geometry_status:geometry.status,
    tendon_path_search_complete:searchComplete,
    coupling_status:"tendon_path_geometry_with_series_elastic_equilibrium_candidate" as const,
    coupling_limitations:[
      "肌腱路径长度是独立几何量，不等于整个肌腱—肌肉单元长度；求解使用调用方显式提供的 musculotendon_length_m。",
      "路径长度来自输入的离散或走廊内连续折线候选；若走廊搜索未穷尽，路径可能不是最短可行路径。",
      "该接口分别报告肌腱路径几何长度与串联弹性求解结果；不建立二者之间未经定义的长度等式，也不传递骨面接触力、摩擦或张力分布。",
      "串联弹性求解仍是现有沙盒近似模型，不是经过个体校准的人体生理模型。",
    ],
  };
}

