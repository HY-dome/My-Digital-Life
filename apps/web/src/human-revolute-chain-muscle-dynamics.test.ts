import { describe, expect, it } from "vitest";
import { stepRevoluteChainMuscleDynamics } from "./human-revolute-chain-muscle-dynamics";
import type { JointMuscleTorqueResult } from "./human-joint-muscle-torque";

function torque(joint_id:string,net_torque_newton_meters:number):JointMuscleTorqueResult {
  return {joint_id,net_torque_newton_meters,positive_torque_newton_meters:Math.max(0,net_torque_newton_meters),
    negative_torque_newton_meters:Math.min(0,net_torque_newton_meters),contributions:[],
    model_status:"sandbox_estimate",assumptions:["test fixture"]};
}

describe("revolute chain muscle dynamics integration",()=>{
  it("advances a revolute body from its assembled inertia and muscle torque",()=>{
    const result=stepRevoluteChainMuscleDynamics({
      joints:[{joint_id:"hip",parent_joint_id:null,origin_world_m:{x:0,y:0,z:0},axis_world:{x:0,y:0,z:1}}],
      bodies:[{body_id:"thigh",attached_joint_id:"hip",center_of_mass_world_m:{x:1,y:0,z:0},mass_kg:2,
        inertia_world_kg_m2:{xx:0.5,xy:0,xz:0,yy:0.5,yz:0,zz:0.5}}],
      joint_muscle_torques:[torque("hip",5)],
      generalized_position_radians:[0],
      generalized_velocity_radians_per_second:[0],
      elapsed_seconds:0.01
    });
    expect(result.mass_matrix_kg_m2[0][0]).toBeCloseTo(2.5,12);
    expect(result.generalized_muscle_force_newton_meters).toEqual([5]);
    expect(result.generalized_acceleration_per_second_squared[0]).toBeCloseTo(2,12);
    expect(result.generalized_velocity_per_second[0]).toBeCloseTo(0.02,12);
    expect(result.generalized_position[0]).toBeCloseTo(0.0002,12);
  });

  it("includes gravity generalized force in the muscle-driven dynamics step",()=>{
    const result=stepRevoluteChainMuscleDynamics({
      joints:[{joint_id:"hip",parent_joint_id:null,origin_world_m:{x:0,y:0,z:0},axis_world:{x:0,y:0,z:1}}],
      bodies:[{body_id:"thigh",attached_joint_id:"hip",center_of_mass_world_m:{x:1,y:0,z:0},mass_kg:2,
        inertia_world_kg_m2:{xx:0.5,xy:0,xz:0,yy:0.5,yz:0,zz:0.5}}],
      joint_muscle_torques:[torque("hip",5)],
      gravity_world_m_per_s2:{x:0,y:-9.81,z:0},
      generalized_position_radians:[0],
      generalized_velocity_radians_per_second:[0],
      elapsed_seconds:0.01
    });
    expect(result.generalized_gravity_force_newtons_or_newton_meters[0]).toBeCloseTo(-19.62,12);
    expect(result.net_generalized_force[0]).toBeCloseTo(-14.62,12);
    expect(result.generalized_acceleration_per_second_squared[0]).toBeCloseTo(-5.848,12);
  });

  it("rejects a muscle torque for a joint outside the current chain",()=>{
    expect(()=>stepRevoluteChainMuscleDynamics({
      joints:[{joint_id:"hip",parent_joint_id:null,origin_world_m:{x:0,y:0,z:0},axis_world:{x:0,y:0,z:1}}],
      bodies:[{body_id:"thigh",attached_joint_id:"hip",center_of_mass_world_m:{x:1,y:0,z:0},mass_kg:2,
        inertia_world_kg_m2:{xx:0.5,xy:0,xz:0,yy:0.5,yz:0,zz:0.5}}],
      joint_muscle_torques:[torque("knee",1)],
      generalized_position_radians:[0],
      generalized_velocity_radians_per_second:[0],
      elapsed_seconds:0.01
    })).toThrow(/不在当前广义坐标/);
  });
});
