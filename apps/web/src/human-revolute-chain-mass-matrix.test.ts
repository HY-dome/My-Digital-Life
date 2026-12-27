import { describe, expect, it } from "vitest";
import { assembleRevoluteChainGeneralizedMassMatrix } from "./human-revolute-chain-mass-matrix";

describe("revolute chain generalized mass matrix integration",()=>{
  it("connects ancestor Jacobians to rigid-body mass and inertia assembly",()=>{
    const result=assembleRevoluteChainGeneralizedMassMatrix([
      {joint_id:"hip",parent_joint_id:null,origin_world_m:{x:0,y:0,z:0},axis_world:{x:0,y:0,z:2}}
    ],[
      {body_id:"thigh",attached_joint_id:"hip",center_of_mass_world_m:{x:1,y:0,z:0},mass_kg:2,inertia_world_kg_m2:{xx:0.5,xy:0,xz:0,yy:0.5,yz:0,zz:0.5}},
      {body_id:"shank",attached_joint_id:"hip",center_of_mass_world_m:{x:2,y:0,z:0},mass_kg:1,inertia_world_kg_m2:{xx:0.2,xy:0,xz:0,yy:0.2,yz:0,zz:0.2}}
    ]);
    expect(result.generalized_coordinate_order).toEqual(["hip"]);
    expect(result.mass_matrix_kg_m2[0][0]).toBeCloseTo(6.7,12);
    expect(result.contributing_body_count).toBe(2);
    expect(result.model_status).toBe("sandbox_estimate");
  });

  it("rejects duplicate bodies and invalid mass properties through the integrated path",()=>{
    const joint={joint_id:"root",parent_joint_id:null,origin_world_m:{x:0,y:0,z:0},axis_world:{x:0,y:0,z:1}};
    const body={body_id:"body",attached_joint_id:"root",center_of_mass_world_m:{x:1,y:0,z:0},mass_kg:1,inertia_world_kg_m2:{xx:1,xy:0,xz:0,yy:1,yz:0,zz:1}};
    expect(()=>assembleRevoluteChainGeneralizedMassMatrix([joint],[body,{...body}])).toThrow(/必须唯一/);
    expect(()=>assembleRevoluteChainGeneralizedMassMatrix([joint],[{...body,mass_kg:0}])).toThrow(/质量/);
  });
});
