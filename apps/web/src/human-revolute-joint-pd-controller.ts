export type RevoluteJointControlTarget = {
  joint_id:string;
  target_angle_radians:number;
  target_angular_velocity_radians_per_second?:number;
  proportional_gain_newton_meter_per_radian:number;
  derivative_gain_newton_meter_second_per_radian:number;
  maximum_torque_newton_meters:number;
  minimum_angle_radians:number;
  maximum_angle_radians:number;
};

/**
 * 逐关节 PD 位置/速度控制器，输出限幅后的广义执行器力矩。
 * 不进行动力学积分；调用方负责将输出并入广义力并使用当前状态反馈。
 */
export function calculateRevoluteJointControlTorques(input:{
  generalized_coordinate_order:string[];
  generalized_position_radians:number[];
  generalized_velocity_radians_per_second:number[];
  targets:RevoluteJointControlTarget[];
}) {
  const n=input.generalized_coordinate_order.length;
  if(!Number.isInteger(n)||n<1||n>128)throw new Error("控制关节维度必须在1到128之间");
  if(input.generalized_position_radians.length!==n||input.generalized_velocity_radians_per_second.length!==n)throw new Error("控制器位置、速度与关节顺序维度必须一致");
  const indices=new Map<string,number>();
  input.generalized_coordinate_order.forEach((id,index)=>{
    if(typeof id!=="string"||!id.trim()||indices.has(id))throw new Error("控制关节标识不能为空且必须唯一");
    indices.set(id,index);
  });
  if(!Array.isArray(input.targets)||input.targets.length>n)throw new Error("控制目标数量不得超过关节数量");
  const seen=new Set<string>();
  const torques=Array(n).fill(0);
  const diagnostics:Array<{joint_id:string;position_error_radians:number;velocity_error_radians_per_second:number;unclamped_torque_newton_meters:number;applied_torque_newton_meters:number;torque_saturated:boolean;at_position_limit:boolean}>=[];
  for(const target of input.targets){
    const index=indices.get(target.joint_id);
    if(index===undefined)throw new Error("控制目标引用了未知关节："+target.joint_id);
    if(seen.has(target.joint_id))throw new Error("控制目标关节标识不得重复："+target.joint_id);
    seen.add(target.joint_id);
    const position=input.generalized_position_radians[index],velocity=input.generalized_velocity_radians_per_second[index];
    const desiredVelocity=target.target_angular_velocity_radians_per_second??0;
    const values=[position,velocity,target.target_angle_radians,desiredVelocity,target.proportional_gain_newton_meter_per_radian,target.derivative_gain_newton_meter_second_per_radian,target.maximum_torque_newton_meters,target.minimum_angle_radians,target.maximum_angle_radians];
    if(values.some(value=>!Number.isFinite(value)))throw new Error("控制目标和反馈状态必须为有限数值："+target.joint_id);
    if(target.minimum_angle_radians>=target.maximum_angle_radians||target.target_angle_radians<target.minimum_angle_radians||target.target_angle_radians>target.maximum_angle_radians)throw new Error("控制目标角度超出有效限位："+target.joint_id);
    if(position<target.minimum_angle_radians-1e-8||position>target.maximum_angle_radians+1e-8)throw new Error("当前关节角度已超出控制限位："+target.joint_id);
    if(target.proportional_gain_newton_meter_per_radian<0||target.proportional_gain_newton_meter_per_radian>100000||
      target.derivative_gain_newton_meter_second_per_radian<0||target.derivative_gain_newton_meter_second_per_radian>100000||
      target.maximum_torque_newton_meters<=0||target.maximum_torque_newton_meters>10000)throw new Error("控制增益或力矩上限超出沙盒范围："+target.joint_id);
    const positionError=target.target_angle_radians-position;
    const velocityError=desiredVelocity-velocity;
    const raw=target.proportional_gain_newton_meter_per_radian*positionError+
      target.derivative_gain_newton_meter_second_per_radian*velocityError;
    if(!Number.isFinite(raw))throw new Error("控制器计算得到非有限力矩："+target.joint_id);
    const applied=Math.max(-target.maximum_torque_newton_meters,Math.min(target.maximum_torque_newton_meters,raw));
    torques[index]=applied;
    diagnostics.push({joint_id:target.joint_id,position_error_radians:positionError,velocity_error_radians_per_second:velocityError,
      unclamped_torque_newton_meters:raw,applied_torque_newton_meters:applied,
      torque_saturated:Math.abs(raw-applied)>1e-10,
      at_position_limit:Math.abs(position-target.minimum_angle_radians)<1e-8||Math.abs(position-target.maximum_angle_radians)<1e-8});
  }
  return {
    generalized_coordinate_order:[...input.generalized_coordinate_order],
    generalized_control_torque_newton_meters:torques,
    joint_diagnostics:diagnostics,
    model_status:"sandbox_estimate" as const,
    execution:"not_executed" as const,
    assumptions:[
      "使用逐关节 PD 控制律 τ=Kp(q目标−q)+Kd(速度目标−速度)，未包含前馈逆动力学。",
      "输出力矩按关节独立限幅；未进行多关节力矩分配、能耗优化或肌肉冗余分配。",
      "控制增益、目标轨迹与力矩上限由调用方提供，尚未进行人体个体化或稳定性认证。",
      "仅用于数值沙盒研究，不可直接驱动真实人体、外骨骼或医疗设备。"
    ]
  };
}
