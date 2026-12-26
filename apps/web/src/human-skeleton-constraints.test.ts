import { describe, expect, it } from "vitest";
import { solveSkeletonDistanceConstraints, type SkeletonParticle, type BoneDistanceConstraint } from "./human-skeleton-constraints";

const particles:SkeletonParticle[]=[
  {joint_id:"root",position_world_m:{x:0,y:0,z:0},inverse_mass_per_kg:0},
  {joint_id:"hand",position_world_m:{x:2,y:0,z:0},inverse_mass_per_kg:1}
];
const constraints:BoneDistanceConstraint[]=[{constraint_id:"upper-limb",joint_a_id:"root",joint_b_id:"hand",rest_length_m:1,compliance_m_per_newton:0}];

describe("XPBD skeleton distance constraints",()=>{
  it("projects a movable joint anchor to the required bone length",()=>{
    const result=solveSkeletonDistanceConstraints(particles,constraints,{elapsed_seconds:0.01,iterations:8});
    expect(result.particles[0].position_world_m.x).toBe(0);
    expect(result.particles[1].position_world_m.x).toBeCloseTo(1,8);
    expect(result.max_absolute_error_m).toBeLessThanOrEqual(1e-5);
    expect(result.iterations_used).toBe(2);
  });

  it("distributes positional correction according to inverse mass",()=>{
    const input:SkeletonParticle[]=[
      {joint_id:"a",position_world_m:{x:0,y:0,z:0},inverse_mass_per_kg:1},
      {joint_id:"b",position_world_m:{x:2,y:0,z:0},inverse_mass_per_kg:3}
    ];
    const result=solveSkeletonDistanceConstraints(input,[{constraint_id:"bone",joint_a_id:"a",joint_b_id:"b",rest_length_m:1,compliance_m_per_newton:0}],{elapsed_seconds:0.01,iterations:4});
    expect(result.particles[0].position_world_m.x).toBeCloseTo(0.25,8);
    expect(result.particles[1].position_world_m.x).toBeCloseTo(1.25,8);
    const centerOfMass=(result.particles[0].position_world_m.x+result.particles[1].position_world_m.x/3)/(1+1/3);
    expect(centerOfMass).toBeCloseTo(0.5,12);
  });

  it("does not mutate caller-owned particle positions",()=>{
    const input=particles.map(p=>({...p,position_world_m:{...p.position_world_m}}));
    const before=JSON.stringify(input);
    solveSkeletonDistanceConstraints(input,constraints,{elapsed_seconds:0.01,iterations:8});
    expect(JSON.stringify(input)).toBe(before);
  });

  it("supports compliant constraints and reports residual error",()=>{
    const result=solveSkeletonDistanceConstraints(particles,[{...constraints[0],compliance_m_per_newton:0.001}],{elapsed_seconds:0.01,iterations:8});
    expect(result.residuals).toHaveLength(1);
    expect(result.max_absolute_error_m).toBeGreaterThan(0);
    expect(result.model_status).toBe("sandbox_estimate");
  });

  it("rejects invalid endpoints, fixed-fixed constraints, and unsafe solver options",()=>{
    expect(()=>solveSkeletonDistanceConstraints(particles,[{...constraints[0],joint_b_id:"missing"}],{elapsed_seconds:0.01,iterations:4})).toThrow(/无效或相同的关节/);
    expect(()=>solveSkeletonDistanceConstraints([{...particles[0]},{...particles[0],joint_id:"fixed2"}],[{...constraints[0],joint_b_id:"fixed2"}],{elapsed_seconds:0.01,iterations:4})).toThrow(/固定点/);
    expect(()=>solveSkeletonDistanceConstraints(particles,constraints,{elapsed_seconds:0,iterations:4})).toThrow(/时间步长/);
    expect(()=>solveSkeletonDistanceConstraints(particles,constraints,{elapsed_seconds:0.01,iterations:100})).toThrow(/迭代次数/);
    expect(()=>solveSkeletonDistanceConstraints([{...particles[1],inverse_mass_per_kg:-1}],[],{elapsed_seconds:0.01,iterations:4})).toThrow(/逆质量/);
  });
});