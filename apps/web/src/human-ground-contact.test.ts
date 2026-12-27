import { describe,expect,it } from "vitest";
import { evaluateHumanGroundContacts } from "./human-ground-contact";

const parameters={ground_point_world_m:{x:0,y:0,z:0},ground_normal_world:{x:0,y:2,z:0},normal_stiffness_newtons_per_meter:10000,normal_damping_newton_seconds_per_meter:100,friction_coefficient:0.5,tangential_damping_newton_seconds_per_meter:100};

describe("sandbox ground contact",()=>{
  it("computes unilateral normal reaction and dissipative Coulomb-bounded friction",()=>{
    const result=evaluateHumanGroundContacts(parameters,[{contact_id:"left-foot",segment_id:"left-foot",point_world_m:{x:0,y:-0.02,z:0},previous_point_world_m:{x:-0.001,y:-0.02,z:0}}],0.01);
    const contact=result.contacts[0];
    expect(contact.penetration_m).toBeCloseTo(0.02,12);
    expect(contact.normal_force_newtons).toBeCloseTo(200,10);
    expect(contact.friction_force_world_newtons.x).toBeLessThan(0);
    expect(contact.tangential_speed_m_s).toBeCloseTo(0.1,10);
    expect(contact.sliding).toBe(true);
    expect(contact.friction_limit_newtons).toBeCloseTo(parameters.friction_coefficient*contact.normal_force_newtons,10);
    expect(contact.friction_utilization_ratio).toBeCloseTo(0.1,10);
    expect(Math.hypot(contact.friction_force_world_newtons.x,contact.friction_force_world_newtons.z)).toBeLessThanOrEqual(contact.friction_limit_newtons+1e-10);
    expect(result.total_ground_reaction_force_world_newtons.y).toBeCloseTo(200,10);
  });

  it("never creates tensile contact force and returns zero force above the plane",()=>{
    const above=evaluateHumanGroundContacts(parameters,[{contact_id:"toe",segment_id:"foot",point_world_m:{x:0,y:0.01,z:0}}],0.01);
    expect(above.contacts[0].normal_force_newtons).toBe(0);
    expect(above.contacts[0].force_world_newtons).toEqual({x:0,y:0,z:0});
    expect(above.contacts[0].sliding).toBe(false);
    expect(above.contacts[0].tangential_speed_m_s).toBe(0);
    const separating=evaluateHumanGroundContacts(parameters,[{contact_id:"heel",segment_id:"foot",point_world_m:{x:0,y:-0.02,z:0},previous_point_world_m:{x:0,y:-0.05,z:0}}],0.01);
    expect(separating.contacts[0].normal_force_newtons).toBe(0);
    expect(separating.contacts[0].sliding).toBe(false);
  });

  it("keeps low-speed tangential motion distinct from observed sliding",()=>{
    const result=evaluateHumanGroundContacts(parameters,[{contact_id:"heel",segment_id:"foot",point_world_m:{x:0.00005,y:-0.02,z:0},previous_point_world_m:{x:0,y:-0.02,z:0}}],0.01);
    expect(result.contacts[0].contact_active).toBe(true);
    expect(result.contacts[0].sliding).toBe(false);
    expect(result.contacts[0].tangential_speed_m_s).toBeCloseTo(0.005,10);
  });

  it("rejects malformed normals, duplicate IDs and unsafe parameters",()=>{
    expect(()=>evaluateHumanGroundContacts({...parameters,ground_normal_world:{x:0,y:0,z:0}},[],0.01)).toThrow(/非零向量/);
    expect(()=>evaluateHumanGroundContacts(parameters,[{contact_id:"x",segment_id:"foot",point_world_m:{x:0,y:0,z:0}},{contact_id:"x",segment_id:"foot",point_world_m:{x:0,y:0,z:0}}],0.01)).toThrow(/不能为空或重复/);
    expect(()=>evaluateHumanGroundContacts({...parameters,friction_coefficient:4},[],0.01)).toThrow(/摩擦系数/);
    expect(()=>evaluateHumanGroundContacts(parameters,[],0)).toThrow(/时间步长/);
  });
});