import { solveRevoluteChainInverseKinematics, type RevoluteIkInput } from "./human-revolute-chain-inverse-kinematics";
import { evaluateRevoluteSkeletonForwardKinematics } from "./human-revolute-skeleton-forward-kinematics";
import type { SkeletonJointDefinition } from "./human-skeleton-hierarchy";
import type { Vector3 } from "./human-rigid-body-transform";

/**
 * 逆运动学求解后立即把角度映射到骨骼绑定姿态，执行前向运动学并比较末端位置。
 * 此函数只做运动学闭环验算，不推进动力学状态，也不驱动渲染器或真实模型。
 */
export function solveAndValidateRevoluteSkeletonTarget(input:{
  inverse_kinematics:RevoluteIkInput;
  skeleton:SkeletonJointDefinition[];
  actuator_axes_local:Record<string,Vector3>;
  end_effector_local_offset_m:Vector3;
  consistency_tolerance_m?:number;
}) {
  const tolerance=input.consistency_tolerance_m??0.01;
  if(!Number.isFinite(tolerance)||tolerance<0.0001||tolerance>0.1)throw new Error("运动学闭环一致性容差必须在0.1毫米到10厘米之间");
  const inverse=solveRevoluteChainInverseKinematics(input.inverse_kinematics);
  const limits=new Map(input.inverse_kinematics.joint_limits.map(limit=>[limit.joint_id,limit]));
  const actuators=input.inverse_kinematics.joints.map(joint=>{
    const axis=input.actuator_axes_local[joint.joint_id];
    const limit=limits.get(joint.joint_id);
    if(!axis||!limit)throw new Error("逆运动学关节缺少骨骼局部旋转轴或限位："+joint.joint_id);
    return {
      joint_id:joint.joint_id,axis_local:axis,
      angle_radians:inverse.joint_angles_radians[joint.joint_id],
      minimum_angle_radians:limit.minimum_radians,
      maximum_angle_radians:limit.maximum_radians
    };
  });
  const forward=evaluateRevoluteSkeletonForwardKinematics({
    skeleton:input.skeleton,actuators,
    end_effector_joint_id:input.inverse_kinematics.end_effector_joint_id,
    end_effector_local_offset_m:input.end_effector_local_offset_m,
    target_world_m:input.inverse_kinematics.target_world_m
  });
  const discrepancy=Math.hypot(
    inverse.end_effector_world_m.x-forward.end_effector_world_m.x,
    inverse.end_effector_world_m.y-forward.end_effector_world_m.y,
    inverse.end_effector_world_m.z-forward.end_effector_world_m.z
  );
  return {
    inverse_kinematics:inverse,
    forward_kinematics:forward,
    kinematic_consistency_error_m:discrepancy,
    consistency_tolerance_m:tolerance,
    feedback_status:discrepancy<=tolerance?"consistent" as const:"mismatch" as const,
    target_position_error_m:forward.position_error_m,
    execution:"not_executed" as const,
    model_status:"sandbox_estimate" as const,
    assumptions:[
      "将逆运动学角度按同名关节标识映射到骨骼局部旋转执行器，再通过骨骼层级前向运动学重新计算末端位置。",
      "逆运动学世界旋转轴与前向运动学局部旋转轴必须表达同一物理轴，且绑定姿态和世界坐标系必须一致。",
      "若逆向与正向模型的骨架零位、关节轴或末端偏移不一致，反馈会报告 mismatch，不会静默修正。",
      "该闭环只验证几何运动学一致性，不包含质量矩阵、肌肉力矩、动力学积分、接触求解或实际模型驱动。",
      "输出不会自动执行；仅用于沙盒研究。"
    ]
  };
}
