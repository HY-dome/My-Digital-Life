import { describe, expect, it } from "vitest";
import { projectAngularJointConstraint } from "./human-angular-joint-constraints";

const identity={x:0,y:0,z:0,w:1};
const zQuarter={x:0,y:0,z:Math.SQRT1_2,w:Math.SQRT1_2};
const zHalf={x:0,y:0,z:1,w:0};

describe("angular joint constraint projection",()=>{
  it("clamps hinge twist to its angular interval and removes swing",()=>{
    const swingAndTwist={x:0.5,y:0,z:Math.SQRT1_2,w:0.5};
    const result=projectAngularJointConstraint({constraint_id:"elbow",joint_type:"hinge",parent_orientation_world:identity,child_orientation_world:swingAndTwist,axis_parent_local:{x:0,y:0,z:1},min_angle_rad:-Math.PI/4,max_angle_rad:Math.PI/4});
    expect(result.angle_after_rad).toBeCloseTo(Math.PI/4,10);
    expect(result.angular_violation_rad).toBeGreaterThan(0);
    expect(Math.abs(result.child_orientation_world.x)).toBeCloseTo(0,10);
    expect(Math.abs(result.child_orientation_world.z)).toBeCloseTo(Math.sin(Math.PI/8),10);
  });

  it("keeps a hinge pose inside its limits",()=>{
    const result=projectAngularJointConstraint({constraint_id:"knee",joint_type:"hinge",parent_orientation_world:identity,child_orientation_world:zQuarter,axis_parent_local:{x:0,y:0,z:1},min_angle_rad:-Math.PI/2,max_angle_rad:Math.PI/2});
    expect(result.angular_violation_rad).toBeCloseTo(0,10);
  });

  it("limits a spherical joint cone while preserving its rotation axis",()=>{
    const result=projectAngularJointConstraint({constraint_id:"shoulder",joint_type:"ball",parent_orientation_world:identity,child_orientation_world:zHalf,max_cone_angle_rad:Math.PI/3});
    expect(result.angle_before_rad).toBeCloseTo(Math.PI,10);
    expect(result.angle_after_rad).toBeCloseTo(Math.PI/3,10);
    expect(result.child_orientation_world.z).toBeCloseTo(0.5,10);
    expect(result.child_orientation_world.w).toBeCloseTo(Math.sqrt(3)/2,10);
  });

  it("uses the shortest equivalent quaternion arc",()=>{
    const angle=3*Math.PI/2;
    const result=projectAngularJointConstraint({constraint_id:"shoulder",joint_type:"ball",parent_orientation_world:identity,child_orientation_world:{x:0,y:0,z:Math.sin(angle/2),w:Math.cos(angle/2)},max_cone_angle_rad:Math.PI/3});
    expect(result.angle_before_rad).toBeCloseTo(Math.PI/2,10);
  });

  it("rejects invalid angular ranges, axes and quaternions",()=>{
    expect(()=>projectAngularJointConstraint({constraint_id:"",joint_type:"hinge",parent_orientation_world:identity,child_orientation_world:identity,axis_parent_local:{x:0,y:0,z:0},min_angle_rad:-1,max_angle_rad:1})).toThrow(/标识/);
    expect(()=>projectAngularJointConstraint({constraint_id:"h",joint_type:"hinge",parent_orientation_world:identity,child_orientation_world:identity,axis_parent_local:{x:0,y:0,z:0},min_angle_rad:-1,max_angle_rad:1})).toThrow(/旋转轴/);
    expect(()=>projectAngularJointConstraint({constraint_id:"h",joint_type:"hinge",parent_orientation_world:identity,child_orientation_world:identity,axis_parent_local:{x:0,y:0,z:1},min_angle_rad:1,max_angle_rad:-1})).toThrow(/角度范围/);
    expect(()=>projectAngularJointConstraint({constraint_id:"b",joint_type:"ball",parent_orientation_world:identity,child_orientation_world:identity,max_cone_angle_rad:Math.PI+0.1})).toThrow(/锥形活动范围/);
    expect(()=>projectAngularJointConstraint({constraint_id:"b",joint_type:"ball",parent_orientation_world:{x:0,y:0,z:0,w:0},child_orientation_world:identity,max_cone_angle_rad:1})).toThrow(/四元数/);
  });
});