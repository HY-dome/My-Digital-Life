import { describe, expect, it } from "vitest";
import { evaluateRevoluteChainGroundContactGeneralizedForces } from "./human-revolute-chain-ground-contact";

const parameters={ground_point_world_m:{x:0,y:0,z:0},ground_normal_world:{x:0,y:1,z:0},
  normal_stiffness_newtons_per_meter:10000,normal_damping_newton_seconds_per_meter:0,
  friction_coefficient:0.5,tangential_damping_newton_seconds_per_meter:100};

describe("revolute chain ground contact generalized forces",()=>{
  it("maps a foot contact reaction through the contact-point Jacobian",()=>{
    const result=evaluateRevoluteChainGroundContactGeneralizedForces({
      joints:[{joint_id:"hip",parent_joint_id:null,origin_world_m:{x:0,y:0,z:0},axis_world:{x:0,y:0,z:1}}],
      bodies:[{body_id:"foot",attached_joint_id:"hip",center_of_mass_world_m:{x:0.5,y:0,z:0},mass_kg:1,
        inertia_world_kg_m2:{xx:0.2,xy:0,xz:0,yy:0.2,yz:0,zz:0.2}}],
      parameters,
      points:[{contact_id:"left-heel",segment_id:"foot",point_world_m:{x:1,y:-0.02,z:0}}],
      elapsed_seconds:0.01
    });
    expect(result.contact_result.contacts[0].normal_force_newtons).toBeCloseTo(200,12);
    expect(result.generalized_contact_force_newtons_or_newton_meters[0]).toBeCloseTo(200,12);
    expect(result.contact_contributions[0].joint_contributions[0].joint_id).toBe("hip");
  });

  it("rejects a contact point that is not attached to a supplied rigid segment",()=>{
    expect(()=>evaluateRevoluteChainGroundContactGeneralizedForces({
      joints:[{joint_id:"hip",parent_joint_id:null,origin_world_m:{x:0,y:0,z:0},axis_world:{x:0,y:0,z:1}}],
      bodies:[{body_id:"foot",attached_joint_id:"hip",center_of_mass_world_m:{x:0,y:0,z:0},mass_kg:1,
        inertia_world_kg_m2:{xx:0.2,xy:0,xz:0,yy:0.2,yz:0,zz:0.2}}],
      parameters,points:[{contact_id:"heel",segment_id:"unknown",point_world_m:{x:0,y:-0.01,z:0}}],
      elapsed_seconds:0.01
    })).toThrow(/未提供的刚体段/);
  });
});
