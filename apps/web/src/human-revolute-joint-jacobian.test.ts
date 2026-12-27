import { describe, expect, it } from "vitest";
import { buildRevoluteJointBodyJacobians } from "./human-revolute-joint-jacobian";

describe("revolute joint body Jacobians",()=>{
  it("builds linear and angular Jacobians for an ancestor revolute chain",()=>{
    const result=buildRevoluteJointBodyJacobians([
      {joint_id:"elbow",parent_joint_id:"shoulder",origin_world_m:{x:1,y:0,z:0},axis_world:{x:0,y:0,z:2}},
      {joint_id:"shoulder",parent_joint_id:null,origin_world_m:{x:0,y:0,z:0},axis_world:{x:0,y:0,z:1}}
    ],[{body_id:"forearm",attached_joint_id:"elbow",center_of_mass_world_m:{x:2,y:0,z:0}}]);
    expect(result.generalized_coordinate_order).toEqual(["elbow","shoulder"]);
    const jacobian=result.body_jacobians[0];
    expect(jacobian.linear_jacobian_world[0]).toEqual([0,0]);
    expect(jacobian.linear_jacobian_world[1]).toEqual([1,2]);
    expect(jacobian.angular_jacobian_world[2]).toEqual([1,1]);
  });

  it("sets non-ancestor joint columns to zero",()=>{
    const result=buildRevoluteJointBodyJacobians([
      {joint_id:"root",parent_joint_id:null,origin_world_m:{x:0,y:0,z:0},axis_world:{x:0,y:0,z:1}},
      {joint_id:"arm",parent_joint_id:"root",origin_world_m:{x:0,y:0,z:0},axis_world:{x:0,y:1,z:0}},
      {joint_id:"leg",parent_joint_id:"root",origin_world_m:{x:0,y:0,z:0},axis_world:{x:1,y:0,z:0}}
    ],[{body_id:"hand",attached_joint_id:"arm",center_of_mass_world_m:{x:1,y:0,z:0}}]);
    expect(result.body_jacobians[0].angular_jacobian_world[0][2]).toBe(0);
    expect(result.body_jacobians[0].angular_jacobian_world[1][2]).toBe(0);
    expect(result.body_jacobians[0].angular_jacobian_world[2][2]).toBe(0);
  });

  it("rejects invalid roots, cycles, axes, and body attachments",()=>{
    const root={joint_id:"root",parent_joint_id:null,origin_world_m:{x:0,y:0,z:0},axis_world:{x:0,y:0,z:1}};
    const body={body_id:"body",attached_joint_id:"root",center_of_mass_world_m:{x:0,y:0,z:0}};
    expect(()=>buildRevoluteJointBodyJacobians([root,{...root,joint_id:"other"}],[body])).toThrow(/只能有一个根/);
    expect(()=>buildRevoluteJointBodyJacobians([{...root,parent_joint_id:"child"},{...root,joint_id:"child",parent_joint_id:"root"}],[body])).toThrow(/根关节/);
    expect(()=>buildRevoluteJointBodyJacobians([{...root,axis_world:{x:0,y:0,z:0}}],[body])).toThrow(/长度必须大于零/);
    expect(()=>buildRevoluteJointBodyJacobians([root],[{...body,attached_joint_id:"missing"}])).toThrow(/不存在的关节/);
    expect(()=>buildRevoluteJointBodyJacobians([root],[body,{...body,body_id:"body-2"}])).toThrow(/必须唯一/);
  });
});
