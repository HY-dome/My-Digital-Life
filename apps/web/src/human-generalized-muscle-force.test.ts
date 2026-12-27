import { describe, expect, it } from "vitest";
import { assembleGeneralizedMuscleForces } from "./human-generalized-muscle-force";
import type { JointMuscleTorqueResult } from "./human-joint-muscle-torque";

function torque(joint_id:string,net_torque_newton_meters:number):JointMuscleTorqueResult {
  return {joint_id,net_torque_newton_meters,positive_torque_newton_meters:Math.max(0,net_torque_newton_meters),
    negative_torque_newton_meters:Math.min(0,net_torque_newton_meters),contributions:[],
    model_status:"sandbox_estimate",assumptions:["test fixture"]};
}

describe("generalized muscle force assembly",()=>{
  it("maps joint torques into the exact generalized coordinate order",()=>{
    const result=assembleGeneralizedMuscleForces(["hip","knee","ankle"],[torque("ankle",2.5),torque("hip",-4)]);
    expect(result.generalized_muscle_force_newton_meters).toEqual([-4,0,2.5]);
    expect(result.generalized_coordinate_order).toEqual(["hip","knee","ankle"]);
  });

  it("rejects duplicate, unknown and invalid torque records",()=>{
    expect(()=>assembleGeneralizedMuscleForces(["hip"],[torque("hip",1),torque("hip",2)])).toThrow(/不得重复/);
    expect(()=>assembleGeneralizedMuscleForces(["hip"],[torque("knee",1)])).toThrow(/不在当前广义坐标/);
    expect(()=>assembleGeneralizedMuscleForces(["hip"],[torque("hip",Infinity)])).toThrow(/有限且有界/);
    expect(()=>assembleGeneralizedMuscleForces(["hip"],[{...torque("hip",1),model_status:"invalid" as "sandbox_estimate"}])).toThrow(/状态不受支持/);
  });

  it("rejects empty or duplicate generalized coordinate identities",()=>{
    expect(()=>assembleGeneralizedMuscleForces([],[])).toThrow(/必须包含/);
    expect(()=>assembleGeneralizedMuscleForces(["hip","hip"],[])).toThrow(/必须唯一/);
  });
});
