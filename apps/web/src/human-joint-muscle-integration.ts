import type { JointMuscleTorqueResult } from "./human-joint-muscle-torque";
import { stepHumanJointDynamics, type HumanJointDynamicsInput, type HumanJointDynamicsParameters, type HumanJointDynamicsState } from "./human-joint-dynamics";

export function advanceJointFromMuscleTorque(
  muscleTorque: JointMuscleTorqueResult,
  parameters: HumanJointDynamicsParameters,
  state: HumanJointDynamicsState,
  input: Omit<HumanJointDynamicsInput, "muscle_torque_newton_meters">
) {
  if (muscleTorque.model_status !== "sandbox_estimate") throw new Error("不支持的肌肉力矩模型状态");
  if (!Number.isFinite(muscleTorque.net_torque_newton_meters)) throw new Error("肌肉净力矩必须为有限数值");
  const dynamics = stepHumanJointDynamics(parameters, state, {
    ...input, muscle_torque_newton_meters: muscleTorque.net_torque_newton_meters
  });
  return { joint_id: muscleTorque.joint_id, muscle_torque_newton_meters: muscleTorque.net_torque_newton_meters,
    dynamics, model_status: "sandbox_estimate" as const,
    assumptions: ["肌肉净力矩直接作为单自由度关节动力学的肌肉输入力矩。",
      "重力力矩和外部力矩仍需由调用方提供，不会自动推断。",
      "该接口未实现全身多关节耦合与接触求解。"] };
}

export type HumanJointDynamicsBatchInput = {
  joint_id:string;
  parameters:HumanJointDynamicsParameters;
  state:HumanJointDynamicsState;
  input:Omit<HumanJointDynamicsInput,"muscle_torque_newton_meters">;
};

/** 在同一模拟步内推进肌肉系统输出的全部目标关节。
 * 要求力矩、状态与参数集合一一对应；任一输入无效时不返回部分结果。
 */
export function advanceJointsFromMuscleTorques(
  muscleTorques:JointMuscleTorqueResult[],
  jointInputs:HumanJointDynamicsBatchInput[],
){
  if(!Array.isArray(muscleTorques)||!Array.isArray(jointInputs)||muscleTorques.length===0||jointInputs.length===0){
    throw new Error("肌肉关节力矩与动力学输入必须是非空集合");
  }
  const synchronizedStep=jointInputs[0]?.input?.elapsed_seconds;
  if(!Number.isFinite(synchronizedStep)||jointInputs.some(item=>item.input?.elapsed_seconds!==synchronizedStep)){
    throw new Error("同一批次的所有关节必须使用完全一致且有效的模拟时间步长");
  }
  const torqueByJoint=new Map<string,JointMuscleTorqueResult>();
  for(const torque of muscleTorques){
    if(!torque.joint_id?.trim()||torqueByJoint.has(torque.joint_id)) throw new Error("肌肉关节力矩标识不能为空或重复");
    if(torque.model_status!=="sandbox_estimate"||!Number.isFinite(torque.net_torque_newton_meters)) throw new Error(`关节肌肉力矩状态或数值无效：${torque.joint_id}`);
    torqueByJoint.set(torque.joint_id,torque);
  }
  const inputByJoint=new Map<string,HumanJointDynamicsBatchInput>();
  for(const item of jointInputs){
    if(!item.joint_id?.trim()||inputByJoint.has(item.joint_id)) throw new Error("关节动力学输入标识不能为空或重复");
    inputByJoint.set(item.joint_id,item);
  }
  if(muscleTorques.length!==jointInputs.length){
    throw new Error("肌肉关节力矩与动力学输入必须数量一致");
  }
  if([...torqueByJoint.keys()].some(id=>!inputByJoint.has(id))||[...inputByJoint.keys()].some(id=>!torqueByJoint.has(id))){
    throw new Error("肌肉力矩与关节动力学输入的关节集合必须完全一致");
  }
  const results=[...torqueByJoint.keys()].sort().map(joint_id=>{
    const torque=torqueByJoint.get(joint_id)!;
    const item=inputByJoint.get(joint_id)!;
    return advanceJointFromMuscleTorque(torque,item.parameters,item.state,item.input);
  });
  return {
    joint_steps:results,
    joint_count:results.length,
    model_status:"sandbox_estimate" as const,
    assumptions:[
      "所有目标关节在同一调用中使用各自独立的单自由度动力学模型推进；不包含关节间惯性耦合。",
      "肌肉净力矩必须与关节标识一一对应；外部力矩和重力力矩由调用方按关节提供。",
      "每个关节采用相同时间步推进，但本接口不求解全身约束、碰撞、接触或肌肉跨关节功率耦合。",
      "任一关节输入失败时函数抛出异常，不返回部分关节结果。",
      "结果仅为沙盒估计，不可直接用于现实人体或设备控制。",
    ],
  };
}

