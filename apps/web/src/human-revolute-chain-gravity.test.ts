import { describe, expect, it } from "vitest";
import { evaluateRevoluteChainGravityGeneralizedForces } from "./human-revolute-chain-gravity";

describe("revolute chain gravity generalized forces",()=>{
  it("maps gravity through each body's linear Jacobian and ancestor chain",()=>{
    const result=evaluateRevoluteChainGravityGeneralizedForces([
      {joint_id:"hip",parent_joint_id:null,origin_world_m:{x:0,y:0,z:0},axis_world:{x:0,y:0,z:1}},
      {joint_id:"knee",parent_joint_id:"hip",origin_world_m:{x:1,y:0,z:0},axis_world:{x:0,y:0,z:1}}
    ],[
      {body_id:"thigh",attached_joint_id:"hip",center_of_mass_world_m:{x:0.5,y:0,z:0},mass_kg:2},
      {body_id:"shank",attached_joint_id:"knee",center_of_mass_world_m:{x:2,y:0,z:0},mass_kg:1}
    ],{x:0,y:-9.81,z:0});
    expect(result.generalized_coordinate_order).toEqual(["hip","knee"]);
    expect(result.generalized_gravity_force_newtons_or_newton_meters[0]).toBeCloseTo(-24.525,12);
    expect(result.generalized_gravity_force_newtons_or_newton_meters[1]).toBeCloseTo(-9.81,12);
    const thigh=result.body_contributions.find(x=>x.body_id==="thigh")!;
    expect(thigh.joint_contributions[1].generalized_gravity_force).toBe(0);
  });

  it("rejects invalid gravity, masses and duplicate body ids",()=>{
    const joint={joint_id:"hip",parent_joint_id:null,origin_world_m:{x:0,y:0,z:0},axis_world:{x:0,y:0,z:1}};
    const body={body_id:"body",attached_joint_id:"hip",center_of_mass_world_m:{x:1,y:0,z:0},mass_kg:1};
    expect(()=>evaluateRevoluteChainGravityGeneralizedForces([joint],[body],{x:0,y:NaN,z:0})).toThrow(/有限/);
    expect(()=>evaluateRevoluteChainGravityGeneralizedForces([joint],[{...body,mass_kg:0}],{x:0,y:-9.81,z:0})).toThrow(/质量/);
    expect(()=>evaluateRevoluteChainGravityGeneralizedForces([joint],[body,{...body}],{x:0,y:-9.81,z:0})).toThrow(/唯一/);
  });
});
