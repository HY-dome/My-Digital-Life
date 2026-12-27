import { describe, expect, it } from "vitest";
import { stepGeneralizedCoordinateDynamics } from "./human-generalized-coordinate-dynamics";

describe("generalized coordinate dynamics",()=>{
  it("solves a coupled symmetric mass matrix and advances coordinates",()=>{
    const result=stepGeneralizedCoordinateDynamics({
      mass_matrix_kg_m2:[[2,1],[1,2]],
      net_generalized_force:[3,3],
      generalized_position:[0,1],
      generalized_velocity_per_second:[0,0],
      elapsed_seconds:0.01
    });
    expect(result.generalized_acceleration_per_second_squared[0]).toBeCloseTo(1,12);
    expect(result.generalized_acceleration_per_second_squared[1]).toBeCloseTo(1,12);
    expect(result.generalized_velocity_per_second[0]).toBeCloseTo(0.01,12);
    expect(result.generalized_velocity_per_second[1]).toBeCloseTo(0.01,12);
    expect(result.generalized_position[0]).toBeCloseTo(0.0001,12);
    expect(result.generalized_position[1]).toBeCloseTo(1.0001,12);
    expect(result.max_absolute_mass_matrix_residual).toBeLessThan(1e-12);
  });

  it("solves a non-diagonal system with distinct accelerations",()=>{
    const result=stepGeneralizedCoordinateDynamics({
      mass_matrix_kg_m2:[[2,1],[1,3]],
      net_generalized_force:[1,0],
      generalized_position:[0,0],
      generalized_velocity_per_second:[0,0],
      elapsed_seconds:0.01
    });
    expect(result.generalized_acceleration_per_second_squared[0]).toBeCloseTo(0.6,12);
    expect(result.generalized_acceleration_per_second_squared[1]).toBeCloseTo(-0.2,12);
  });

  it("rejects asymmetric, singular, non-positive and mismatched matrices",()=>{
    const base={mass_matrix_kg_m2:[[1,0],[0,1]],net_generalized_force:[0,0],generalized_position:[0,0],generalized_velocity_per_second:[0,0],elapsed_seconds:0.01};
    expect(()=>stepGeneralizedCoordinateDynamics({...base,mass_matrix_kg_m2:[[1,1],[0,1]]})).toThrow(/对称/);
    expect(()=>stepGeneralizedCoordinateDynamics({...base,mass_matrix_kg_m2:[[1,1],[1,1]]})).toThrow(/正定/);
    expect(()=>stepGeneralizedCoordinateDynamics({...base,mass_matrix_kg_m2:[[0,0],[0,1]]})).toThrow(/正定/);
    expect(()=>stepGeneralizedCoordinateDynamics({...base,net_generalized_force:[0]})).toThrow(/维度/);
  });

  it("rejects invalid time steps and non-finite generalized forces",()=>{
    const base={mass_matrix_kg_m2:[[1]],net_generalized_force:[0],generalized_position:[0],generalized_velocity_per_second:[0],elapsed_seconds:0.01};
    expect(()=>stepGeneralizedCoordinateDynamics({...base,elapsed_seconds:0})).toThrow(/时间步长/);
    expect(()=>stepGeneralizedCoordinateDynamics({...base,net_generalized_force:[Infinity]})).toThrow(/有限/);
  });
});
