import type { Quaternion, Vector3 } from "./human-rigid-body-transform";

export type ArticulatedSegmentDefinition = {
  segment_id:string;
  parent_segment_id:string|null;
  root_position_world_m?:Vector3;
  root_orientation_world?:Quaternion;
  parent_anchor_local_m?:Vector3;
  child_anchor_local_m?:Vector3;
  rest_orientation_parent?:Quaternion;
  joint_axis_parent_local?:Vector3;
  joint_angle_radians?:number;
};
export type MusclePathPointDefinition = {point_id:string;segment_id:string;local_m:Vector3};
export type MuscleAttachmentDefinition = {muscle_id:string;origin_segment_id:string;origin_local_m:Vector3;insertion_segment_id:string;insertion_local_m:Vector3;path_points?:MusclePathPointDefinition[]};
export type MuscleKinematicsPreviousState = {muscle_id:string;musculotendon_length_m:number};

type Transform={position:Vector3;orientation:Quaternion};
const ZERO:Vector3={x:0,y:0,z:0};
const IDENTITY:Quaternion={x:0,y:0,z:0,w:1};
function vector(v:Vector3,label:string){for(const [axis,value] of Object.entries(v))if(!Number.isFinite(value)||Math.abs(value)>1e4)throw new Error(`${label}的${axis}分量必须是有限且有界的数值`);}
function quaternion(q:Quaternion,label:string):Quaternion{const n=Math.hypot(q.x,q.y,q.z,q.w);if(!Number.isFinite(n)||n<1e-10)throw new Error(`${label}必须是有限且非零的四元数`);return{x:q.x/n,y:q.y/n,z:q.z/n,w:q.w/n};}
function multiplyQ(a:Quaternion,b:Quaternion):Quaternion{return quaternion({x:a.w*b.x+a.x*b.w+a.y*b.z-a.z*b.y,y:a.w*b.y-a.x*b.z+a.y*b.w+a.z*b.x,z:a.w*b.z+a.x*b.y-a.y*b.x+a.z*b.w,w:a.w*b.w-a.x*b.x-a.y*b.y-a.z*b.z},"组合姿态");}
function rotate(v:Vector3,q:Quaternion):Vector3{const u={x:q.x,y:q.y,z:q.z};const uv={x:u.y*v.z-u.z*v.y,y:u.z*v.x-u.x*v.z,z:u.x*v.y-u.y*v.x};const uuv={x:u.y*uv.z-u.z*uv.y,y:u.z*uv.x-u.x*uv.z,z:u.x*uv.y-u.y*uv.x};return{x:v.x+2*(q.w*uv.x+uuv.x),y:v.y+2*(q.w*uv.y+uuv.y),z:v.z+2*(q.w*uv.z+uuv.z)};}
function add(a:Vector3,b:Vector3):Vector3{return{x:a.x+b.x,y:a.y+b.y,z:a.z+b.z};}
function subtract(a:Vector3,b:Vector3):Vector3{return{x:a.x-b.x,y:a.y-b.y,z:a.z-b.z};}
function scale(v:Vector3,s:number):Vector3{return{x:v.x*s,y:v.y*s,z:v.z*s};}
function axisAngle(axis:Vector3,angle:number):Quaternion{const n=Math.hypot(axis.x,axis.y,axis.z);if(!Number.isFinite(n)||n<1e-8)throw new Error("关节旋转轴必须是有限且非零向量");const half=angle/2,s=Math.sin(half)/n;return quaternion({x:axis.x*s,y:axis.y*s,z:axis.z*s,w:Math.cos(half)},"关节旋转");}

/** Computes world segment frames and musculotendon geometry from a parent-first revolute-joint hierarchy. */
export function evaluateMuscleKinematics(segments:ArticulatedSegmentDefinition[],attachments:MuscleAttachmentDefinition[],previous:MuscleKinematicsPreviousState[],elapsedSeconds:number){
  if(!Number.isFinite(elapsedSeconds)||elapsedSeconds<0.0001||elapsedSeconds>0.05)throw new Error("肌肉运动学时间步长必须在0.0001到0.05秒之间");
  if(segments.length===0)throw new Error("骨骼段列表不能为空");
  const frames=new Map<string,Transform>();
  const jointFrames:Array<{segment_id:string;parent_segment_id:string;joint_origin_world_m:Vector3;joint_axis_world:Vector3}>=[];
  for(const segment of segments){
    if(!segment.segment_id.trim()||frames.has(segment.segment_id))throw new Error("骨骼段标识不能为空或重复");
    if(segment.parent_segment_id===null){
      if(frames.size!==0)throw new Error("当前单根骨架模型只允许一个根骨骼段");
      const position=segment.root_position_world_m??ZERO,orientation=quaternion(segment.root_orientation_world??IDENTITY,"根骨骼姿态");vector(position,"根骨骼世界位置");frames.set(segment.segment_id,{position:{...position},orientation});continue;
    }
    const parent=frames.get(segment.parent_segment_id);if(!parent)throw new Error(`父骨骼段必须先定义且存在：${segment.parent_segment_id}`);
    const parentAnchor=segment.parent_anchor_local_m,childAnchor=segment.child_anchor_local_m,axis=segment.joint_axis_parent_local,rest=segment.rest_orientation_parent;
    if(!parentAnchor||!childAnchor||!axis||!rest||!Number.isFinite(segment.joint_angle_radians)||Math.abs(segment.joint_angle_radians!)>Math.PI*4)throw new Error(`子骨骼段缺少完整关节锚点、轴、静息姿态或角度，或角度超出沙盒范围：${segment.segment_id}`);
    vector(parentAnchor,"父骨骼关节锚点");vector(childAnchor,"子骨骼关节锚点");
    const delta=axisAngle(axis,segment.joint_angle_radians!);
    const orientation=multiplyQ(multiplyQ(parent.orientation,delta),quaternion(rest,"关节静息姿态"));
    const parentAnchorWorld=add(parent.position,rotate(parentAnchor,parent.orientation));
    const position=subtract(parentAnchorWorld,rotate(childAnchor,orientation));
    const axisWorldRaw=rotate(axis,parent.orientation),axisWorldLength=Math.hypot(axisWorldRaw.x,axisWorldRaw.y,axisWorldRaw.z);
    jointFrames.push({segment_id:segment.segment_id,parent_segment_id:segment.parent_segment_id,joint_origin_world_m:parentAnchorWorld,joint_axis_world:scale(axisWorldRaw,1/axisWorldLength)});
    frames.set(segment.segment_id,{position,orientation});
  }
  const previousById=new Map(previous.map(item=>[item.muscle_id,item.musculotendon_length_m]));
  if(previousById.size!==previous.length||previous.some(item=>!item.muscle_id.trim()||!Number.isFinite(item.musculotendon_length_m)||item.musculotendon_length_m<=0))throw new Error("上一帧肌肉长度状态无效或标识重复");
  const ids=attachments.map(item=>item.muscle_id);if(ids.some(id=>!id.trim())||new Set(ids).size!==ids.length)throw new Error("肌肉附着标识不能为空或重复");
  if(previous.some(item=>!ids.includes(item.muscle_id)))throw new Error("上一帧长度状态包含当前不存在的肌肉");
  const muscles=attachments.map(item=>{
    const originFrame=frames.get(item.origin_segment_id),insertionFrame=frames.get(item.insertion_segment_id);
    if(!originFrame||!insertionFrame)throw new Error(`肌肉附着引用了未知骨骼段：${item.muscle_id}`);
    vector(item.origin_local_m,"肌肉起点局部坐标");vector(item.insertion_local_m,"肌肉止点局部坐标");
    const origin=add(originFrame.position,rotate(item.origin_local_m,originFrame.orientation));
    const insertion=add(insertionFrame.position,rotate(item.insertion_local_m,insertionFrame.orientation));
    const pathPoints=item.path_points??[];
    if(!Array.isArray(pathPoints)||pathPoints.length>32)throw new Error(`肌肉路径点必须是数组且每条路径最多 32 个点：${item.muscle_id}`);
    const pathIds=pathPoints.map(point=>point?.point_id);
    const normalizedPathIds=pathIds.map(id=>typeof id==="string"?id.trim():"");
    if(normalizedPathIds.some(id=>!id)||new Set(normalizedPathIds).size!==normalizedPathIds.length)throw new Error(`肌肉路径点标识不能为空或重复：${item.muscle_id}`);
    const pathWorld=pathPoints.map(point=>{if(!point||typeof point.segment_id!=="string"||!point.segment_id.trim())throw new Error(`肌肉路径点缺少有效骨骼段标识：${item.muscle_id}`);const frame=frames.get(point.segment_id);if(!frame)throw new Error(`肌肉路径点引用未知骨骼段：${item.muscle_id}/${point.point_id}`);if(!point.local_m||typeof point.local_m!=="object")throw new Error(`肌肉路径点缺少局部坐标：${item.muscle_id}/${point.point_id}`);vector(point.local_m,`肌肉路径点局部坐标：${point.point_id}`);return add(frame.position,rotate(point.local_m,frame.orientation));});
    const geometryPath=[origin,...pathWorld,insertion];
    let length=0;
    for(let index=1;index<geometryPath.length;index++){const delta=subtract(geometryPath[index],geometryPath[index-1]);length+=Math.hypot(delta.x,delta.y,delta.z);}

    if(!Number.isFinite(length)||length<1e-6||length>10)throw new Error(`肌肉几何长度超出沙盒范围：${item.muscle_id}`);
    const previousLength=previousById.get(item.muscle_id);
    const rate=previousLength===undefined?null:(length-previousLength)/elapsedSeconds;
    return {muscle_id:item.muscle_id,origin_world_m:origin,insertion_world_m:insertion,path_points_world_m:pathWorld,musculotendon_path_world_m:geometryPath,musculotendon_length_m:length,
      musculotendon_length_rate_m_s:rate,
      geometry_status:"kinematic_estimate" as const,
      notes:["长度由骨骼段层级姿态和局部肌肉附着点计算。","长度变化率为当前与上一模拟帧的差分；首次计算没有速度值。","该值是肌腱-肌肉单元几何总长度，不等于肌纤维长度；尚未根据肌腱顺应性求解纤维长度。"]};
  });
  return {segment_frames:[...frames.entries()].map(([segment_id,frame])=>({segment_id,...frame})),joint_frames:jointFrames,muscles,model_status:"sandbox_estimate" as const,
    assumptions:["仅支持单根、父节点先于子节点的树形骨架，每个子段通过一个理想转动关节连接。","关节使用父段局部坐标中的固定旋转轴；不支持自由度耦合、平移关节或闭环骨架约束。","可选路径点由外部审核几何数据提供并绑定到骨骼段；当前仅按折线段求和，不自动推断绕骨包裹、滑轮接触或软组织滑移。",
      "未包含骨骼形变、软组织滑移、肌肉绕骨滑动的自动求解及肌腱弹性。","几何长度与长度变化率不可直接当作肌纤维长度和缩短速度，需后续串联肌腱模型分解。","参数和附着点必须来自审核解剖数据或明确标记的假设数据，仅用于沙盒研究。"]};
}

export type MuscleGeometricMomentArmEstimate = {
  muscle_id: string;
  joint_segment_id: string;
  musculotendon_length_derivative_m_per_rad: number;
  signed_moment_arm_m: number;
  finite_difference_step_radians: number;
  status: "sandbox_geometric_estimate";
};

/**
 * 通过中心有限差分从肌腱-肌肉单元路径长度推导几何力臂。
 *
 * 约定 signed_moment_arm_m = -dL/dq，使正值对应正向关节力矩的虚功符号约定。
 * 该估计依赖当前提供的折线路径点；不会求解骨表面接触、绕骨切点或肌腱顺应性。
 */
export function evaluateMuscleGeometricMomentArms(
  segments: ArticulatedSegmentDefinition[],
  attachments: MuscleAttachmentDefinition[],
  elapsedSeconds: number,
  finiteDifferenceStepRadians = 1e-4
): MuscleGeometricMomentArmEstimate[] {
  if (!Number.isFinite(finiteDifferenceStepRadians) ||
      finiteDifferenceStepRadians < 1e-6 || finiteDifferenceStepRadians > 0.05) {
    throw new Error("几何力臂有限差分步长必须在 1e-6 到 0.05 弧度之间");
  }
  // 先执行基准姿态计算，复用运动学入口对骨架、附着点和路径数据的完整校验。
  const baseline = evaluateMuscleKinematics(segments, attachments, [], elapsedSeconds);
  const baselineIds = baseline.muscles.map((muscle) => muscle.muscle_id);
  const estimates: MuscleGeometricMomentArmEstimate[] = [];
  for (const segment of segments) {
    if (segment.parent_segment_id === null) continue;
    const angle = segment.joint_angle_radians;
    if (!Number.isFinite(angle)) {
      throw new Error(`关节角度无效，无法计算几何力臂：${segment.segment_id}`);
    }
    const plusAngle = angle! + finiteDifferenceStepRadians;
    const minusAngle = angle! - finiteDifferenceStepRadians;
    if (Math.abs(plusAngle) > Math.PI * 4 || Math.abs(minusAngle) > Math.PI * 4) {
      throw new Error(`关节角度接近沙盒边界，无法执行中心有限差分：${segment.segment_id}`);
    }
    const plusSegments = segments.map((item) => item.segment_id === segment.segment_id
      ? { ...item, joint_angle_radians: plusAngle } : item);
    const minusSegments = segments.map((item) => item.segment_id === segment.segment_id
      ? { ...item, joint_angle_radians: minusAngle } : item);
    const plus = evaluateMuscleKinematics(plusSegments, attachments, [], elapsedSeconds);
    const minus = evaluateMuscleKinematics(minusSegments, attachments, [], elapsedSeconds);
    const plusLengths = new Map(plus.muscles.map((muscle) => [muscle.muscle_id, muscle.musculotendon_length_m]));
    const minusLengths = new Map(minus.muscles.map((muscle) => [muscle.muscle_id, muscle.musculotendon_length_m]));
    if (plusLengths.size !== baselineIds.length || minusLengths.size !== baselineIds.length) {
      throw new Error("有限差分姿态中的肌肉集合与基准姿态不一致");
    }
    for (const muscleId of baselineIds) {
      const plusLength = plusLengths.get(muscleId);
      const minusLength = minusLengths.get(muscleId);
      if (plusLength === undefined || minusLength === undefined) {
        throw new Error(`有限差分姿态缺少肌肉长度：${muscleId}`);
      }
      const derivative = (plusLength - minusLength) / (2 * finiteDifferenceStepRadians);
      const momentArm = -derivative;
      if (!Number.isFinite(derivative) || !Number.isFinite(momentArm) || Math.abs(momentArm) > 10) {
        throw new Error(`几何力臂结果超出沙盒数值范围：${muscleId}/${segment.segment_id}`);
      }
      estimates.push({
        muscle_id: muscleId,
        joint_segment_id: segment.segment_id,
        musculotendon_length_derivative_m_per_rad: derivative,
        signed_moment_arm_m: momentArm,
        finite_difference_step_radians: finiteDifferenceStepRadians,
        status: "sandbox_geometric_estimate"
      });
    }
  }
  return estimates;
}
