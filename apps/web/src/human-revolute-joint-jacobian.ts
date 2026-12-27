export type Vector3 = { x:number; y:number; z:number };
export type RevoluteJointWorldDefinition = {
  joint_id:string;
  parent_joint_id:string|null;
  origin_world_m:Vector3;
  axis_world:Vector3;
};
export type RigidBodyCenterWorldDefinition = {
  body_id:string;
  attached_joint_id:string;
  center_of_mass_world_m:Vector3;
};

function validateVector(value:Vector3,label:string):void {
  if(!value||![value.x,value.y,value.z].every(Number.isFinite)||[value.x,value.y,value.z].some(component=>Math.abs(component)>1e6)){
    throw new Error(`${label}必须是有限且有界的三维向量`);
  }
}
function cross(a:Vector3,b:Vector3):Vector3 {
  return {x:a.y*b.z-a.z*b.y,y:a.z*b.x-a.x*b.z,z:a.x*b.y-a.y*b.x};
}

/**
 * 为指定的旋转关节广义坐标顺序生成刚体质心的世界坐标雅可比。
 * 对祖先旋转关节 j：Jv_j = axis_j × (body_COM - joint_origin)，Jw_j = axis_j。
 * 关节轴和原点必须已由调用方变换到同一世界坐标系。
 */
export function buildRevoluteJointBodyJacobians(
  joints:RevoluteJointWorldDefinition[],
  bodies:RigidBodyCenterWorldDefinition[]
) {
  if(!Array.isArray(joints)||joints.length===0||joints.length>512) throw new Error("旋转关节数量必须在1到512之间");
  if(!Array.isArray(bodies)||bodies.length===0||bodies.length>512) throw new Error("刚体数量必须在1到512之间");
  const jointById=new Map<string,RevoluteJointWorldDefinition>();
  const children=new Map<string,string[]>();
  const roots:RevoluteJointWorldDefinition[]=[];
  for(const joint of joints){
    if(!joint.joint_id?.trim()||jointById.has(joint.joint_id)) throw new Error("旋转关节标识不能为空且必须唯一");
    validateVector(joint.origin_world_m,`关节${joint.joint_id}世界原点`);
    validateVector(joint.axis_world,`关节${joint.joint_id}世界轴`);
    if(Math.hypot(joint.axis_world.x,joint.axis_world.y,joint.axis_world.z)<1e-10) throw new Error(`关节${joint.joint_id}的旋转轴长度必须大于零`);
    jointById.set(joint.joint_id,joint);
    if(joint.parent_joint_id===null) roots.push(joint);
  }
  if(roots.length!==1) throw new Error("旋转关节层级必须且只能有一个根关节");
  for(const joint of joints){
    if(joint.parent_joint_id===null) continue;
    if(!jointById.has(joint.parent_joint_id)) throw new Error(`关节${joint.joint_id}引用了不存在的父关节`);
    const list=children.get(joint.parent_joint_id)??[];
    list.push(joint.joint_id);
    children.set(joint.parent_joint_id,list);
  }
  const visiting=new Set<string>(),visited=new Set<string>();
  const visit=(id:string):void=>{
    if(visiting.has(id)) throw new Error(`旋转关节层级存在循环依赖：${id}`);
    if(visited.has(id)) return;
    visiting.add(id);
    for(const child of children.get(id)??[]) visit(child);
    visiting.delete(id);
    visited.add(id);
  };
  visit(roots[0].joint_id);
  if(visited.size!==joints.length) throw new Error("旋转关节层级存在断开分支或无法到达的循环");
  const order=joints.map(joint=>joint.joint_id);
  const indexById=new Map(order.map((id,index)=>[id,index]));
  const normalizedAxis=new Map<string,Vector3>();
  for(const joint of joints){
    const length=Math.hypot(joint.axis_world.x,joint.axis_world.y,joint.axis_world.z);
    normalizedAxis.set(joint.joint_id,{x:joint.axis_world.x/length,y:joint.axis_world.y/length,z:joint.axis_world.z/length});
  }
  const bodyIds=new Set<string>();
  const result=bodies.map(body=>{
    if(!body.body_id?.trim()||bodyIds.has(body.body_id)) throw new Error("刚体标识不能为空且必须唯一");
    bodyIds.add(body.body_id);
    if(!jointById.has(body.attached_joint_id)) throw new Error(`刚体${body.body_id}附着到不存在的关节`);
    validateVector(body.center_of_mass_world_m,`刚体${body.body_id}质心`);
    const ancestors=new Set<string>();
    let current:string|null=body.attached_joint_id;
    while(current!==null){
      if(ancestors.has(current)) throw new Error(`刚体${body.body_id}的关节祖先链存在循环`);
      ancestors.add(current);
      current=jointById.get(current)!.parent_joint_id;
    }
    const linear=Array.from({length:3},()=>Array(joints.length).fill(0));
    const angular=Array.from({length:3},()=>Array(joints.length).fill(0));
    for(const id of ancestors){
      const joint=jointById.get(id)!;
      const axis=normalizedAxis.get(id)!;
      const offset={x:body.center_of_mass_world_m.x-joint.origin_world_m.x,y:body.center_of_mass_world_m.y-joint.origin_world_m.y,z:body.center_of_mass_world_m.z-joint.origin_world_m.z};
      const velocity=cross(axis,offset);
      const column=indexById.get(id)!;
      linear[0][column]=velocity.x; linear[1][column]=velocity.y; linear[2][column]=velocity.z;
      angular[0][column]=axis.x; angular[1][column]=axis.y; angular[2][column]=axis.z;
    }
    return {body_id:body.body_id,linear_jacobian_world:linear,angular_jacobian_world:angular};
  });
  return {
    generalized_coordinate_order:order,
    body_jacobians:result,
    model_status:"sandbox_estimate" as const,
    assumptions:[
      "仅支持绕固定世界轴的旋转关节；每列对应一个输入关节的角广义坐标。",
      "关节世界轴、关节世界原点和刚体质心必须来自同一时刻、同一世界坐标系的姿态计算。",
      "只将附着关节及其祖先关节计入该刚体雅可比；非祖先关节列为零。",
      "未实现浮动基座、平移关节、球关节多自由度、闭环机构或关节约束求解。",
      "本函数不计算质量、惯性张量、科氏/离心项、重力项或肌肉广义力。",
      "仅用于沙盒研究，不可直接用于真实人体、外骨骼或医疗设备控制。"
    ]
  };
}
