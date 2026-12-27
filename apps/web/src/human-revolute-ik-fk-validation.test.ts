import {describe,expect,it} from "vitest";
import {solveAndValidateRevoluteSkeletonTarget} from "./human-revolute-ik-fk-validation";
import type {SkeletonJointDefinition} from "./human-skeleton-hierarchy";
const identity={x:0,y:0,z:0,w:1};
const skeleton:SkeletonJointDefinition[]=[
 {joint_id:"shoulder",parent_joint_id:null,local_position_m:{x:0,y:0,z:0},local_orientation:identity},
 {joint_id:"elbow",parent_joint_id:"shoulder",local_position_m:{x:1,y:0,z:0},local_orientation:identity},
 {joint_id:"hand",parent_joint_id:"elbow",local_position_m:{x:1,y:0,z:0},local_orientation:identity}
];
const base={
 inverse_kinematics:{
  joints:[
   {joint_id:"shoulder",parent_joint_id:null,origin_world_m:{x:0,y:0,z:0},axis_world:{x:0,y:0,z:1}},
   {joint_id:"elbow",parent_joint_id:"shoulder",origin_world_m:{x:1,y:0,z:0},axis_world:{x:0,y:0,z:1}}
  ],
  end_effector_joint_id:"elbow",
  end_effector_world_m:{x:2,y:0,z:0},
  target_world_m:{x:1.5,y:0.5,z:0},
  joint_angles_radians:{shoulder:0,elbow:0},
  joint_limits:[
   {joint_id:"shoulder",minimum_radians:-1.5,maximum_radians:1.5},
   {joint_id:"elbow",minimum_radians:-1.5,maximum_radians:1.5}
  ]
 },
 skeleton,
 actuator_axes_local:{shoulder:{x:0,y:0,z:1},elbow:{x:0,y:0,z:1}},
 end_effector_local_offset_m:{x:1,y:0,z:0}
};
describe("逆运动学与前向骨骼运动学闭环验算",()=>{
 it("对同一关节链求解并用前向运动学复核末端位置",()=>{
  const result=solveAndValidateRevoluteSkeletonTarget(base);
  expect(result.inverse_kinematics.status).toBe("converged");
  expect(result.feedback_status).toBe("consistent");
  expect(result.kinematic_consistency_error_m).toBeLessThanOrEqual(0.01);
  expect(result.target_position_error_m).toBeLessThanOrEqual(0.005);
  expect(result.execution).toBe("not_executed");
 });
 it("当逆向与正向骨架零位不一致时明确报告不一致",()=>{
  const result=solveAndValidateRevoluteSkeletonTarget({...base,skeleton:skeleton.map(j=>j.joint_id==="elbow"?{...j,local_position_m:{x:0.8,y:0,z:0}}:j)});
  expect(result.feedback_status).toBe("mismatch");
 });
 it("拒绝缺少局部旋转轴的关节映射",()=>{
  expect(()=>solveAndValidateRevoluteSkeletonTarget({...base,actuator_axes_local:{shoulder:{x:0,y:0,z:1}}})).toThrow(/局部旋转轴/);
 });
});
