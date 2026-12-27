import { evaluateRevoluteSkeletonForwardKinematics, type RevoluteSkeletonActuator } from "./human-revolute-skeleton-forward-kinematics";
import type { SkeletonJointDefinition } from "./human-skeleton-hierarchy";
import type { RevoluteJointWorldDefinition } from "./human-revolute-joint-jacobian";
import { rotateBodyLocalVectorToWorld, type Vector3 } from "./human-rigid-body-transform";

/**
 * 将动力学广义坐标投影为骨骼姿态，并验证输入的世界关节轴/原点与该姿态一致。
 * 该校验用于阻止“固定世界轴动力学”与“随骨架层级旋转的局部轴”发生静默坐标系错配。
 */
export function projectRevoluteDynamicsStateToSkeletonPose(input:{
  skeleton:SkeletonJointDefinition[];
  dynamics_joints:RevoluteJointWorldDefinition[];
  generalized_coordinate_order:string[];
  generalized_position_radians:number[];
  actuators:Array<{joint_id:string;axis_local:Vector3;minimum_angle_radians:number;maximum_angle_radians:number}>;
  end_effector_joint_id:string;
  end_effector_local_offset_m:Vector3;
  consistency_tolerance_m?:number;
  axis_tolerance_radians?:number;
}) {
  const positionTolerance=input.consistency_tolerance_m??0.002;
  const axisTolerance=input.axis_tolerance_radians??0.01;
  if(!Number.isFinite(positionTolerance)||positionTolerance<1e-5||positionTolerance>0.05)throw new Error("关节位置一致性容差必须在0.01毫米到5厘米之间");
  if(!Number.isFinite(axisTolerance)||axisTolerance<1e-4||axisTolerance>0.2)throw new Error("关节轴一致性容差必须在0.0001到0.2弧度之间");
  const order=input.generalized_coordinate_order;
  const angles=input.generalized_position_radians;
  if(!Array.isArray(order)||order.length===0||order.length>128||angles.length!==order.length)throw new Error("动力学广义坐标顺序与角度维度必须一致且在1到128之间");
  if(new Set(order).size!==order.length||order.some(id=>typeof id!=="string"||!id.trim()))throw new Error("动力学广义坐标关节标识必须唯一且非空");
  if(angles.some(angle=>!Number.isFinite(angle)))throw new Error("动力学关节角度必须是有限数值");
  if(input.actuators.length!==order.length||input.dynamics_joints.length!==order.length)throw new Error("骨骼执行器、动力学关节与广义坐标数量必须一致");
  const actuatorById=new Map(input.actuators.map(item=>[item.joint_id,item]));
  const dynamicById=new Map(input.dynamics_joints.map(item=>[item.joint_id,item]));
  if(actuatorById.size!==order.length||dynamicById.size!==order.length)throw new Error("骨骼执行器和动力学关节标识不得重复");
  const actuators:RevoluteSkeletonActuator[]=order.map((id,index)=>{
    const actuator=actuatorById.get(id);
    if(!actuator)throw new Error("广义坐标缺少骨骼执行器配置："+id);
    return {...actuator,angle_radians:angles[index]};
  });
  const forward=evaluateRevoluteSkeletonForwardKinematics({
    skeleton:input.skeleton,actuators,
    end_effector_joint_id:input.end_effector_joint_id,
    end_effector_local_offset_m:input.end_effector_local_offset_m
  });
  const poseById=new Map(forward.joint_world_poses.map(pose=>[pose.joint_id,pose]));
  const skeletonById=new Map(input.skeleton.map(joint=>[joint.joint_id,joint]));
  const axisErrors:Array<{joint_id:string;position_error_m:number;axis_error_radians:number}>=[];
  for(const id of order){
    const dynamic=dynamicById.get(id)!;
    const pose=poseById.get(id);
    if(!pose)throw new Error("动力学关节未映射到骨骼层级："+id);
    let expectedParent=pose.parent_joint_id;
    while(expectedParent!==null&&!actuatorById.has(expectedParent))expectedParent=skeletonById.get(expectedParent)?.parent_joint_id??null;
    if(dynamic.parent_joint_id!==expectedParent)throw new Error("动力学与骨骼折叠后的父子层级不一致："+id);
    const positionError=Math.hypot(dynamic.origin_world_m.x-pose.position_world_m.x,dynamic.origin_world_m.y-pose.position_world_m.y,dynamic.origin_world_m.z-pose.position_world_m.z);
    const localAxis=actuatorById.get(id)!.axis_local;
    const expectedAxis=rotateBodyLocalVectorToWorld(localAxis,pose.orientation_world);
    const axisLength=Math.hypot(dynamic.axis_world.x,dynamic.axis_world.y,dynamic.axis_world.z);
    if(!Number.isFinite(axisLength)||axisLength<1e-10)throw new Error("动力学关节世界旋转轴必须是有限非零向量："+id);
    const actualAxis={x:dynamic.axis_world.x/axisLength,y:dynamic.axis_world.y/axisLength,z:dynamic.axis_world.z/axisLength};
    const expectedLength=Math.hypot(expectedAxis.x,expectedAxis.y,expectedAxis.z);
    const dot=Math.max(-1,Math.min(1,(actualAxis.x*expectedAxis.x+actualAxis.y*expectedAxis.y+actualAxis.z*expectedAxis.z)/expectedLength));
    const axisError=Math.acos(dot);
    axisErrors.push({joint_id:id,position_error_m:positionError,axis_error_radians:axisError});
    if(positionError>positionTolerance)throw new Error("动力学关节原点与骨骼前向运动学位置不一致："+id);
    if(axisError>axisTolerance)throw new Error("动力学世界旋转轴与骨骼局部旋转轴变换结果不一致："+id);
  }
  return {
    ...forward,
    dynamics_skeleton_consistency:{status:"consistent" as const,position_tolerance_m:positionTolerance,axis_tolerance_radians:axisTolerance,joint_errors:axisErrors},
    generalized_coordinate_order:[...order],
    generalized_position_radians:[...angles],
    execution:"not_executed" as const,
    model_status:"sandbox_estimate" as const,
    assumptions:[
      "将动力学广义坐标按关节标识映射为相对骨骼绑定姿态的局部执行器角度。",
      "逐关节验证动力学世界原点与骨骼 FK 关节位置、动力学世界轴与骨骼局部轴变换结果的一致性；不一致时拒绝输出姿态。",
      "动力学关节定义必须描述与输入广义坐标相同时间点的世界轴和世界原点。",
      "此适配器不重新计算质量矩阵、质心、惯性张量、接触点或动力学力；调用方必须在下一步动力学积分前按新姿态更新这些数据。",
      "该模块只验证关节几何映射，不构成完整多体动力学或真实人体控制。"
    ]
  };
}
