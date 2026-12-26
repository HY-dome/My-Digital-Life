import { describe, expect, it } from "vitest";
import { evaluateSkeletonWorldPoses, type SkeletonJointDefinition } from "./human-skeleton-hierarchy";

const half=Math.SQRT1_2;
const quarterTurn={x:0,y:0,z:half,w:half};
const identity={x:0,y:0,z:0,w:1};

describe("articulated skeleton hierarchy forward kinematics",()=>{
  it("evaluates parent-child world positions independent of input order",()=>{
    const joints:SkeletonJointDefinition[]=[
      {joint_id:"hand",parent_joint_id:"elbow",local_position_m:{x:1,y:0,z:0},local_orientation:identity},
      {joint_id:"root",parent_joint_id:null,local_position_m:{x:2,y:3,z:0},local_orientation:quarterTurn},
      {joint_id:"elbow",parent_joint_id:"root",local_position_m:{x:1,y:0,z:0},local_orientation:identity}
    ];
    const poses=evaluateSkeletonWorldPoses(joints);
    expect(poses.map(p=>p.joint_id)).toEqual(["root","elbow","hand"]);
    expect(poses[1].position_world_m.x).toBeCloseTo(2,12);
    expect(poses[1].position_world_m.y).toBeCloseTo(4,12);
    expect(poses[2].position_world_m.x).toBeCloseTo(2,12);
    expect(poses[2].position_world_m.y).toBeCloseTo(5,12);
    expect(poses[2].depth).toBe(2);
  });

  it("composes parent and local orientations",()=>{
    const poses=evaluateSkeletonWorldPoses([
      {joint_id:"root",parent_joint_id:null,local_position_m:{x:0,y:0,z:0},local_orientation:quarterTurn},
      {joint_id:"child",parent_joint_id:"root",local_position_m:{x:0,y:0,z:0},local_orientation:quarterTurn}
    ]);
    expect(Math.abs(poses[1].orientation_world.z)).toBeCloseTo(1,12);
    expect(Math.abs(poses[1].orientation_world.w)).toBeCloseTo(0,12);
  });

  it("rejects duplicate ids, missing parents, multiple roots, and invalid quaternions",()=>{
    const root:SkeletonJointDefinition={joint_id:"root",parent_joint_id:null,local_position_m:{x:0,y:0,z:0},local_orientation:identity};
    expect(()=>evaluateSkeletonWorldPoses([root,{...root}])).toThrow(/重复/);
    expect(()=>evaluateSkeletonWorldPoses([root,{joint_id:"child",parent_joint_id:"absent",local_position_m:{x:0,y:0,z:0},local_orientation:identity}])).toThrow(/不存在的父关节/);
    expect(()=>evaluateSkeletonWorldPoses([root,{...root,joint_id:"root2"}])).toThrow(/一个根关节/);
    expect(()=>evaluateSkeletonWorldPoses([{...root,local_orientation:{x:0,y:0,z:0,w:0}}])).toThrow(/四元数/);
  });

  it("rejects cycles and disconnected branches",()=>{
    const joints:SkeletonJointDefinition[]=[
      {joint_id:"root",parent_joint_id:null,local_position_m:{x:0,y:0,z:0},local_orientation:identity},
      {joint_id:"a",parent_joint_id:"b",local_position_m:{x:0,y:0,z:0},local_orientation:identity},
      {joint_id:"b",parent_joint_id:"a",local_position_m:{x:0,y:0,z:0},local_orientation:identity}
    ];
    expect(()=>evaluateSkeletonWorldPoses(joints)).toThrow(/循环或断开/);
  });
});