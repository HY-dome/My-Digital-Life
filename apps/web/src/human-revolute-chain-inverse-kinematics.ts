import { buildRevoluteJointBodyJacobians, type RevoluteJointWorldDefinition, type Vector3 } from "./human-revolute-joint-jacobian";

export type RevoluteIkJointLimit={joint_id:string;minimum_radians:number;maximum_radians:number};
export type RevoluteIkInput={
  joints:RevoluteJointWorldDefinition[];
  end_effector_joint_id:string;
  end_effector_world_m:Vector3;
  target_world_m:Vector3;
  joint_angles_radians:Record<string,number>;
  joint_limits:RevoluteIkJointLimit[];
  maximum_iterations?:number;
  position_tolerance_m?:number;
  damping?:number;
  maximum_joint_step_radians?:number;
};
function add(a:Vector3,b:Vector3):Vector3{return{x:a.x+b.x,y:a.y+b.y,z:a.z+b.z};}
function subtract(a:Vector3,b:Vector3):Vector3{return{x:a.x-b.x,y:a.y-b.y,z:a.z-b.z};}
function scale(a:Vector3,s:number):Vector3{return{x:a.x*s,y:a.y*s,z:a.z*s};}
function norm(a:Vector3):number{return Math.hypot(a.x,a.y,a.z);}
function dot(a:Vector3,b:Vector3):number{return a.x*b.x+a.y*b.y+a.z*b.z;}
function cross(a:Vector3,b:Vector3):Vector3{return{x:a.y*b.z-a.z*b.y,y:a.z*b.x-a.x*b.z,z:a.x*b.y-a.y*b.x};}
function rotateAroundAxis(point:Vector3,origin:Vector3,axis:Vector3,angle:number):Vector3{
  const relative=subtract(point,origin),cos=Math.cos(angle),sin=Math.sin(angle);
  return add(origin,add(add(scale(relative,cos),scale(cross(axis,relative),sin)),scale(axis,dot(axis,relative)*(1-cos))));
}
function solve3(matrix:number[][],rhs:number[]):number[]{
  const a=matrix.map((row,i)=>[...row,rhs[i]]);
  for(let column=0;column<3;column++){
    let pivot=column;
    for(let row=column+1;row<3;row++)if(Math.abs(a[row][column])>Math.abs(a[pivot][column]))pivot=row;
    if(Math.abs(a[pivot][column])<1e-14)throw new Error("逆运动学阻尼矩阵不可求解");
    [a[column],a[pivot]]=[a[pivot],a[column]];
    const divisor=a[column][column];
    for(let j=column;j<4;j++)a[column][j]/=divisor;
    for(let row=0;row<3;row++)if(row!==column){const factor=a[row][column];for(let j=column;j<4;j++)a[row][j]-=factor*a[column][j];}
  }
  return a.map(row=>row[3]);
}
function validateVector(v:Vector3,label:string):void{
  if(!v||![v.x,v.y,v.z].every(Number.isFinite)||[v.x,v.y,v.z].some(x=>Math.abs(x)>1e5))throw new Error(label+"必须是有限且有界的三维向量");
}

/** 阻尼最小二乘位置逆运动学；每轮重算雅可比并更新后代关节的世界姿态。 */
export function solveRevoluteChainInverseKinematics(input:RevoluteIkInput){
  validateVector(input.end_effector_world_m,"末端位置");validateVector(input.target_world_m,"目标位置");
  const joints=input.joints.map(j=>({...j,origin_world_m:{...j.origin_world_m},axis_world:{...j.axis_world}}));
  if(!Array.isArray(joints)||joints.length===0||joints.length>128)throw new Error("逆运动学关节数量必须在1到128之间");
  const maximumIterations=input.maximum_iterations??40,tolerance=input.position_tolerance_m??0.005;
  const damping=input.damping??0.05,maxStep=input.maximum_joint_step_radians??0.15;
  if(!Number.isInteger(maximumIterations)||maximumIterations<1||maximumIterations>200)throw new Error("逆运动学迭代次数必须在1到200之间");
  if(!Number.isFinite(tolerance)||tolerance<0.0001||tolerance>0.1)throw new Error("末端位置容差必须在0.1毫米到10厘米之间");
  if(!Number.isFinite(damping)||damping<0.001||damping>2)throw new Error("逆运动学阻尼必须在0.001到2之间");
  if(!Number.isFinite(maxStep)||maxStep<0.001||maxStep>0.5)throw new Error("单次关节角增量必须在0.001到0.5弧度之间");
  const byId=new Map(joints.map(j=>[j.joint_id,j]));
  if(byId.size!==joints.length)throw new Error("逆运动学关节标识必须唯一");
  const endJoint=byId.get(input.end_effector_joint_id);
  if(!endJoint)throw new Error("末端执行器必须绑定到有效关节");
  const limits=new Map(input.joint_limits.map(limit=>[limit.joint_id,limit]));
  if(limits.size!==input.joint_limits.length)throw new Error("关节限位标识必须唯一");
  const angleState={...input.joint_angles_radians};
  for(const joint of joints){
    const angle=angleState[joint.joint_id],limit=limits.get(joint.joint_id);
    if(!Number.isFinite(angle)||!limit||!Number.isFinite(limit.minimum_radians)||!Number.isFinite(limit.maximum_radians)||limit.minimum_radians>limit.maximum_radians)throw new Error("每个关节都必须提供有效角度和有效限位："+joint.joint_id);
    if(angle<limit.minimum_radians-1e-9||angle>limit.maximum_radians+1e-9)throw new Error("当前关节角度超出限位："+joint.joint_id);
  }
  if(joints.filter(j=>j.parent_joint_id===null).length!==1)throw new Error("逆运动学必须使用单根关节树");
  for(const joint of joints)if(joint.parent_joint_id!==null&&!byId.has(joint.parent_joint_id))throw new Error("逆运动学关节引用了不存在的父关节："+joint.joint_id);
  const ancestors=new Map<string,Set<string>>();
  for(const joint of joints){
    const chain=new Set<string>();let current: string|null=joint.joint_id;
    while(current!==null){
      if(chain.has(current))throw new Error("逆运动学关节层级存在循环："+current);
      chain.add(current);current=byId.get(current)?.parent_joint_id??null;
    }
    ancestors.set(joint.joint_id,chain);
  }
  const descendants=new Map<string,Set<string>>();
  for(const joint of joints)descendants.set(joint.joint_id,new Set(joints.filter(candidate=>ancestors.get(candidate.joint_id)!.has(joint.joint_id)).map(candidate=>candidate.joint_id)));
  const endAncestors=ancestors.get(input.end_effector_joint_id)!;
  if(joints.some(j=>!ancestors.get(j.joint_id)!.has(joints.find(root=>root.parent_joint_id===null)!.joint_id)))throw new Error("逆运动学关节树存在断开分支");
  let endEffector={...input.end_effector_world_m};
  let error=norm(subtract(input.target_world_m,endEffector));
  let iterations=0;const limitHits=new Set<string>();
  for(;iterations<maximumIterations&&error>tolerance;iterations++){
    const activeJoints=joints.filter(j=>endAncestors.has(j.joint_id));
    const jacobian=buildRevoluteJointBodyJacobians(activeJoints,[{body_id:"ik_end_effector",attached_joint_id:input.end_effector_joint_id,center_of_mass_world_m:endEffector}]);
    const j=jacobian.body_jacobians[0].linear_jacobian_world;
    const errorVector=subtract(input.target_world_m,endEffector);
    const normalMatrix=Array.from({length:3},(_,r)=>Array.from({length:3},(_,c)=>{
      let value=0;for(let k=0;k<activeJoints.length;k++)value+=j[r][k]*j[c][k];return value+(r===c?damping*damping:0);
    }));
    const solved=solve3(normalMatrix,[errorVector.x,errorVector.y,errorVector.z]);
    const delta=activeJoints.map((_,k)=>j[0][k]*solved[0]+j[1][k]*solved[1]+j[2][k]*solved[2]);
    let changed=false;
    for(let k=activeJoints.length-1;k>=0;k--){
      const joint=byId.get(activeJoints[k].joint_id)!;
      const axisLength=norm(joint.axis_world);
      if(axisLength<1e-10)throw new Error("逆运动学关节旋转轴不能为零："+joint.joint_id);
      const axis=scale(joint.axis_world,1/axisLength);
      const requested=Math.max(-maxStep,Math.min(maxStep,delta[k]));
      const limit=limits.get(joint.joint_id)!;
      const next=Math.max(limit.minimum_radians,Math.min(limit.maximum_radians,angleState[joint.joint_id]+requested));
      const applied=next-angleState[joint.joint_id];
      if(Math.abs(applied-requested)>1e-8)limitHits.add(joint.joint_id);
      if(Math.abs(applied)<1e-10)continue;
      angleState[joint.joint_id]=next;changed=true;
      for(const descendantId of descendants.get(joint.joint_id)!){
        const affected=byId.get(descendantId)!;
        affected.origin_world_m=rotateAroundAxis(affected.origin_world_m,joint.origin_world_m,axis,applied);
        affected.axis_world=rotateAroundAxis(affected.axis_world,{x:0,y:0,z:0},axis,applied);
      }
      endEffector=rotateAroundAxis(endEffector,joint.origin_world_m,axis,applied);
    }
    error=norm(subtract(input.target_world_m,endEffector));
    if(!changed)break;
  }
  return {
    status:error<=tolerance?"converged" as const:"not_converged" as const,
    end_effector_world_m:endEffector,target_world_m:input.target_world_m,
    position_error_m:error,iterations,joint_angles_radians:angleState,
    joint_limit_hits:[...limitHits],execution:"not_executed" as const,model_status:"sandbox_estimate" as const,
    assumptions:[
      "采用阻尼最小二乘位置逆运动学，每轮根据当前世界关节轴、原点和末端位置重算雅可比。",
      "末端执行器必须明确绑定到关节树中的一个关节；只有该关节及其祖先参与求解。",
      "只求解末端位置，不求解末端朝向、足底姿态、双脚协调或全身姿态目标。",
      "输入关节角度必须与输入世界关节轴、原点及末端位置对应同一当前姿态。",
      "不包含碰撞约束、接触约束、肌肉执行、动力学积分或 MHR 骨架绑定；结果不会自动执行。",
      "仅用于沙盒研究，不可直接用于真实人体、外骨骼或医疗设备控制。"
    ]
  };
}
