import type { JointMuscleTorqueResult } from "./human-joint-muscle-torque";

/**
 * 将已审核力臂计算得到的逐关节净肌肉力矩，按广义坐标顺序装配为广义肌肉力。
 * 当前仅适用于每个广义坐标对应一个同名旋转关节角坐标的情形。
 */
export function assembleGeneralizedMuscleForces(
  generalizedCoordinateOrder:string[],
  jointTorques:JointMuscleTorqueResult[]
) {
  if(!Array.isArray(generalizedCoordinateOrder)||generalizedCoordinateOrder.length===0||generalizedCoordinateOrder.length>512){
    throw new Error("广义坐标顺序必须包含1到512项");
  }
  const coordinateIndex=new Map<string,number>();
  generalizedCoordinateOrder.forEach((id,index)=>{
    if(typeof id!=="string"||!id.trim()||coordinateIndex.has(id)) throw new Error("广义坐标关节标识不能为空且必须唯一");
    coordinateIndex.set(id,index);
  });
  if(!Array.isArray(jointTorques)||jointTorques.length>512) throw new Error("关节肌肉力矩记录不得超过512项");
  const values=Array(generalizedCoordinateOrder.length).fill(0);
  const seen=new Set<string>();
  for(const item of jointTorques){
    if(!item||typeof item.joint_id!=="string"||!item.joint_id.trim()||seen.has(item.joint_id)){
      throw new Error("关节肌肉力矩标识不能为空且不得重复");
    }
    seen.add(item.joint_id);
    if(item.model_status!=="sandbox_estimate") throw new Error(`关节${item.joint_id}的肌肉力矩模型状态不受支持`);
    if(!Number.isFinite(item.net_torque_newton_meters)||Math.abs(item.net_torque_newton_meters)>1e8){
      throw new Error(`关节${item.joint_id}的净肌肉力矩必须是有限且有界的数值`);
    }
    const index=coordinateIndex.get(item.joint_id);
    if(index===undefined) throw new Error(`关节${item.joint_id}不在当前广义坐标顺序中`);
    values[index]=item.net_torque_newton_meters;
  }
  return {
    generalized_coordinate_order:[...generalizedCoordinateOrder],
    generalized_muscle_force_newton_meters:values,
    model_status:"sandbox_estimate" as const,
    assumptions:[
      "输入力矩必须来自已审核解剖拓扑与已审核姿态条件下的肌肉力臂计算。",
      "每个广义坐标当前对应一个同名旋转关节角坐标，广义力单位为牛顿·米。",
      "缺少某个关节力矩记录时该坐标肌肉广义力按零处理。",
      "不支持浮动根节点、平移自由度、球关节多自由度、闭环机构或一般约束坐标变换。",
      "未包含重力、外载荷、被动关节结构、接触力、阻尼或科氏/离心偏置项。",
      "仅用于沙盒研究，不可直接用于真实人体、外骨骼或医疗设备控制。"
    ]
  };
}
