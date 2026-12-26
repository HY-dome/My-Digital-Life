import { describe, expect, it } from "vitest";
import { evaluateMuscleActuator } from "./human-muscle-actuator";

const base={muscle_id:"biceps",origin_world_m:{x:0,y:1,z:0},insertion_world_m:{x:1,y:0,z:0},joint_center_world_m:{x:0,y:0,z:0},activation:1,maximum_isometric_force_n:1000,optimal_fiber_length_m:0.1,current_fiber_length_m:0.1,fiber_velocity_m_s:0,maximum_contraction_velocity_m_s:1};

describe("muscle actuator",()=>{
  it("produces isometric tension and the expected insertion moment",()=>{
    const result=evaluateMuscleActuator(base);
    expect(result.tension_n).toBeCloseTo(1000,10);
    expect(result.insertion_force_world_n.y).toBeCloseTo(1000/Math.sqrt(2),10);
    expect(result.origin_force_world_n.y).toBeCloseTo(-1000/Math.sqrt(2),10);
    expect(result.joint_torque_world_nm.z).toBeCloseTo(1000/Math.sqrt(2),10);
  });

  it("scales active tension with activation",()=>{
    const result=evaluateMuscleActuator({...base,activation:0.25});
    expect(result.active_tension_n).toBeCloseTo(250,10);
  });

  it("reduces active tension away from optimal fiber length",()=>{
    const result=evaluateMuscleActuator({...base,current_fiber_length_m:0.145});
    expect(result.active_force_length_factor).toBeLessThan(1);
    expect(result.active_tension_n).toBeLessThan(1000);
  });

  it("adds passive tension when fibers are stretched beyond optimal length",()=>{
    const result=evaluateMuscleActuator({...base,activation:0,current_fiber_length_m:0.15});
    expect(result.active_tension_n).toBe(0);
    expect(result.passive_tension_n).toBeGreaterThan(0);
    expect(result.tension_n).toBe(result.passive_tension_n);
  });

  it("rejects invalid activation, fiber parameters and degenerate geometry",()=>{
    expect(()=>evaluateMuscleActuator({...base,activation:1.1})).toThrow(/激活程度/);
    expect(()=>evaluateMuscleActuator({...base,current_fiber_length_m:0})).toThrow(/肌纤维长度/);
    expect(()=>evaluateMuscleActuator({...base,maximum_contraction_velocity_m_s:0})).toThrow(/肌纤维速度/);
    expect(()=>evaluateMuscleActuator({...base,origin_world_m:base.insertion_world_m})).toThrow(/重合/);
    expect(()=>evaluateMuscleActuator({...base,maximum_isometric_force_n:Infinity})).toThrow(/有限/);
  });
});