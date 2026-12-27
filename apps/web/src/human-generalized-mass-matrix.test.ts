import { describe, expect, it } from "vitest";
import { assembleGeneralizedMassMatrix } from "./human-generalized-mass-matrix";

const inertia={xx:1,xy:0,xz:0,yy:1,yz:0,zz:3};
const zero=[[0],[0],[0]];

describe("generalized mass matrix assembly",()=>{
  it("assembles translational and rotational inertia contributions",()=>{
    const result=assembleGeneralizedMassMatrix([{
      body_id:"torso",
      mass_kg:2,
      inertia_world_kg_m2:inertia,
      linear_jacobian_world:[[1,0],[0,1],[0,0]],
      angular_jacobian_world:[[0,0],[0,0],[1,1]]
    }],2);
    expect(result.mass_matrix_kg_m2).toEqual([[5,3],[3,5]]);
    expect(result.contributing_body_count).toBe(1);
  });

  it("adds independent body contributions into the same generalized matrix",()=>{
    const result=assembleGeneralizedMassMatrix([
      {body_id:"a",mass_kg:2,inertia_world_kg_m2:inertia,linear_jacobian_world:[[1],[0],[0]],angular_jacobian_world:zero},
      {body_id:"b",mass_kg:3,inertia_world_kg_m2:inertia,linear_jacobian_world:[[0],[1],[0]],angular_jacobian_world:zero}
    ],1);
    expect(result.mass_matrix_kg_m2[0][0]).toBe(5);
    expect(result.contributing_body_count).toBe(2);
  });

  it("rejects duplicate bodies, invalid inertia and malformed Jacobians",()=>{
    const body={body_id:"a",mass_kg:1,inertia_world_kg_m2:inertia,linear_jacobian_world:[[1],[0],[0]],angular_jacobian_world:zero};
    expect(()=>assembleGeneralizedMassMatrix([body,{...body}],1)).toThrow(/必须唯一/);
    expect(()=>assembleGeneralizedMassMatrix([{...body,inertia_world_kg_m2:{...inertia,xx:0}}],1)).toThrow(/正定/);
    expect(()=>assembleGeneralizedMassMatrix([{...body,linear_jacobian_world:[[1,0],[0,1],[0,0]]}],1)).toThrow(/3×/);
  });

  it("rejects invalid masses, empty body sets and dimensions",()=>{
    const body={body_id:"a",mass_kg:1,inertia_world_kg_m2:inertia,linear_jacobian_world:[[1],[0],[0]],angular_jacobian_world:zero};
    expect(()=>assembleGeneralizedMassMatrix([],1)).toThrow(/刚体数量/);
    expect(()=>assembleGeneralizedMassMatrix([{...body,mass_kg:0}],1)).toThrow(/质量/);
    expect(()=>assembleGeneralizedMassMatrix([body],0)).toThrow(/维度/);
  });
});
