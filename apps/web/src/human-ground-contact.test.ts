import { describe,expect,it } from "vitest";
import { evaluateHumanGroundContacts } from "./human-ground-contact";
import { evaluateHumanPostureStability } from "./human-posture-stability";
import { planHumanBalanceRecoveryStep } from "./human-balance-recovery-step";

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


  it("connects double support, single support, swing, touchdown and recovered double support",()=>{
    const footPoints=(side:"left"|"right",height:number,shiftX=0)=>[
      {contact_id:`${side}-heel-out`,segment_id:`${side}-foot`,point_world_m:{x:(side==="left"?-0.3:0.1)+shiftX,y:height,z:-0.15}},
      {contact_id:`${side}-heel-in`,segment_id:`${side}-foot`,point_world_m:{x:(side==="left"?-0.1:0.3)+shiftX,y:height,z:-0.15}},
      {contact_id:`${side}-toe-in`,segment_id:`${side}-foot`,point_world_m:{x:(side==="left"?-0.1:0.3)+shiftX,y:height,z:0.15}},
      {contact_id:`${side}-toe-out`,segment_id:`${side}-foot`,point_world_m:{x:(side==="left"?-0.3:0.1)+shiftX,y:height,z:0.15}}
    ];
    let previous=new Map<string,{x:number;y:number;z:number}>();
    const sample=(leftHeight:number,rightHeight:number,leftShift=0,rightShift=0)=>{
      const points=[...footPoints("left",leftHeight,leftShift),...footPoints("right",rightHeight,rightShift)].map(point=>({
        ...point,previous_point_world_m:previous.get(point.contact_id)
      }));
      const result=evaluateHumanGroundContacts(parameters,points,0.01);
      previous=new Map(points.map(point=>[point.contact_id,point.point_world_m]));
      return result;
    };
    const stability=(contacts:ReturnType<typeof evaluateHumanGroundContacts>["contacts"],velocityX=0)=>{
      const support_points=contacts.filter(contact=>contact.contact_active).map(contact=>({
        contact_id:contact.contact_id,
        point_world_m:{x:contact.point_world_m.x,y:0,z:contact.point_world_m.z}
      }));
      return evaluateHumanPostureStability({
        segment_frames:[{segment_id:"torso",position:{x:0,y:1,z:0},orientation:{x:0,y:0,z:0,w:1}}],
        mass_properties:[{segment_id:"torso",mass_kg:60,center_of_mass_local_m:{x:0,y:0,z:0}}],
        support_points,ground_point_world_m:{x:0,y:0,z:0},ground_normal_world:{x:0,y:1,z:0},
        gravity_direction_world:{x:0,y:-1,z:0},center_of_mass_velocity_world_mps:{x:velocityX,y:0,z:0}
      });
    };

    const doubleSupport=sample(-0.01,-0.01);
    expect(doubleSupport.contacts.filter(contact=>contact.contact_active)).toHaveLength(8);
    expect(stability(doubleSupport.contacts).stability).toBe("inside_support_polygon");

    const singleSupport=sample(-0.01,0.04,0.02);
    expect(singleSupport.contacts.filter(contact=>contact.contact_active)).toHaveLength(4);
    expect(singleSupport.contacts.filter(contact=>contact.contact_active&&contact.sliding)).toHaveLength(4);
    const balance=stability(singleSupport.contacts,3);
    expect(balance.stability).toBe("outside_support_polygon");
    expect(balance.dynamic_balance?.stability).toBe("outside_capture_region");
    const recovery=planHumanBalanceRecoveryStep({
      capture_point_world_m:balance.dynamic_balance!.capture_point_world_m!,
      left_foot_world_m:{x:-0.2,y:0,z:0},right_foot_world_m:{x:0.2,y:0,z:0},
      support_side:"left",ground_point_world_m:{x:0,y:0,z:0},ground_normal_world:{x:0,y:1,z:0},
      max_step_distance_m:0.5
    });
    expect(recovery.swing_side).toBe("right");
    expect(recovery.status).toBe("bounded_step");
    expect(recovery.execution).toBe("not_executed");

    const swing=sample(-0.01,0.08,0.02,0.02);
    expect(swing.contacts.filter(contact=>contact.contact_active)).toHaveLength(4);
    expect(swing.contacts.filter(contact=>contact.segment_id==="right-foot").every(contact=>!contact.contact_active)).toBe(true);

    const touchdown=sample(-0.01,-0.01,0.02,0.02);
    expect(touchdown.contacts.filter(contact=>contact.contact_active)).toHaveLength(8);
    expect(touchdown.contacts.filter(contact=>contact.segment_id==="right-foot").every(contact=>contact.normal_force_newtons>0)).toBe(true);
    expect(stability(touchdown.contacts).stability).toBe("inside_support_polygon");

    const restored=sample(-0.01,-0.01,0.02,0.02);
    expect(restored.contacts.filter(contact=>contact.contact_active)).toHaveLength(8);
    expect(stability(restored.contacts).stability).toBe("inside_support_polygon");
  });

  it("rejects malformed normals, duplicate IDs and unsafe parameters",()=>{
    expect(()=>evaluateHumanGroundContacts({...parameters,ground_normal_world:{x:0,y:0,z:0}},[],0.01)).toThrow(/非零向量/);
    expect(()=>evaluateHumanGroundContacts(parameters,[{contact_id:"x",segment_id:"foot",point_world_m:{x:0,y:0,z:0}},{contact_id:"x",segment_id:"foot",point_world_m:{x:0,y:0,z:0}}],0.01)).toThrow(/不能为空或重复/);
    expect(()=>evaluateHumanGroundContacts({...parameters,friction_coefficient:4},[],0.01)).toThrow(/摩擦系数/);
    expect(()=>evaluateHumanGroundContacts(parameters,[],0)).toThrow(/时间步长/);
  });
});