import type { RevoluteIkInput, solveRevoluteChainInverseKinematics } from "./human-revolute-chain-inverse-kinematics";
import { solveRevoluteChainInverseKinematics as solveIk } from "./human-revolute-chain-inverse-kinematics";
import type { RevoluteJointControlTarget } from "./human-revolute-joint-pd-controller";

export type RevoluteIkControlSettings=Omit<RevoluteJointControlTarget,"target_angle_radians">;

/**
 * 将逆运动学求得的关节角转换为 PD 控制目标。
 * 只有 IK 明确收敛时才生成可供动力学运行时使用的控制目标。
 */
export function createRevoluteControlTargetsFromIk(input:{
  inverse_kinematics:RevoluteIkInput;
  control_settings:RevoluteIkControlSettings[];
}) {
  const inverse=solveIk(input.inverse_kinematics);
  const settings=new Map<string,RevoluteIkControlSettings>();
  for(const setting of input.control_settings){
    if(settings.has(setting.joint_id))throw new Error("控制参数关节标识不得重复："+setting.joint_id);
    settings.set(setting.joint_id,setting);
  }
  if(inverse.status!=="converged"){
    return {inverse_kinematics:inverse,ready:false as const,control_targets:[] as RevoluteJointControlTarget[],
      reason:"逆运动学未收敛，不生成执行控制目标。",execution:"not_executed" as const,model_status:"sandbox_estimate" as const};
  }
  const controlTargets:RevoluteJointControlTarget[]=[];
  for(const [jointId,angle] of Object.entries(inverse.joint_angles_radians)){
    const setting=settings.get(jointId);
    if(!setting)continue;
    if(angle<setting.minimum_angle_radians-1e-8||angle>setting.maximum_angle_radians+1e-8)throw new Error("逆运动学输出超出控制器关节限位："+jointId);
    controlTargets.push({...setting,target_angle_radians:angle});
  }
  if(controlTargets.length===0)throw new Error("收敛的逆运动学结果没有匹配的关节控制参数");
  return {
    inverse_kinematics:inverse,
    ready:true as const,
    control_targets:controlTargets,
    reason:"逆运动学已收敛；控制目标可传入关节链动力学运行时。",
    execution:"not_executed" as const,
    model_status:"sandbox_estimate" as const
  };
}
