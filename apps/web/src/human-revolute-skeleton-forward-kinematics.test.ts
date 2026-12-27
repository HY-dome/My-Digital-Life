import {describe,expect,it} from "vitest";
import {evaluateRevoluteSkeletonForwardKinematics} from "./human-revolute-skeleton-forward-kinematics";
import type {SkeletonJointDefinition} from "./human-skeleton-hierarchy";
const identity={x:0,y:0,z:0,w:1};
const skeleton:SkeletonJointDefinition[]=[
 {joint_id:"root",parent_joint_id:null,local_position_m:{x:0,y:0,z:0},local_orientation:identity},
 {joint_id:"shoulder",parent_joint_id:"root",local_position_m:{x:1,y:0,z:0},local_orientation:identity},
 {joint_id:"hand",parent_joint_id:"shoulder",local_position_m:{x:1,y:0,z:0},local_orientation:identity}
];
describe("旋转骨骼前向运动学",()=>{
 it("把局部关节角度传播到后代并计算末端世界位置",()=>{
  const result=evaluateRevoluteSkeletonForwardKinematics({skeleton,actuators:[{joint_id:"shoulder",axis_local:{x:0,y:0,z:1},angle_radians:Math.PI/2,minimum_angle_radians:-Math.PI,maximum_angle_radians:Math.PI}],end_effector_joint_id:"hand",end_effector_local_offset_m:{x:0,y:0,z:0}});
  expect(result.end_effector_world_m.x).toBeCloseTo(1,8);
  expect(result.end_effector_world_m.y).toBeCloseTo(1,8);
  expect(result.execution).toBe("not_executed");
 });
 it("使用末端局部偏移并计算目标误差",()=>{
  const result=evaluateRevoluteSkeletonForwardKinematics({skeleton,actuators:[{joint_id:"shoulder",axis_local:{x:0,y:0,z:1},angle_radians:0,minimum_angle_radians:-1,maximum_angle_radians:1}],end_effector_joint_id:"hand",end_effector_local_offset_m:{x:0.5,y:0,z:0},target_world_m:{x:2.5,y:0,z:0}});
  expect(result.end_effector_world_m.x).toBeCloseTo(2.5,8);
  expect(result.position_error_m).toBeCloseTo(0,8);
 });
 it("拒绝越限角度、未知关节和零旋转轴",()=>{
  const actuator={joint_id:"shoulder",axis_local:{x:0,y:0,z:1},angle_radians:2,minimum_angle_radians:-1,maximum_angle_radians:1};
  const base={skeleton,actuators:[actuator],end_effector_joint_id:"hand",end_effector_local_offset_m:{x:0,y:0,z:0}};
  expect(()=>evaluateRevoluteSkeletonForwardKinematics(base)).toThrow(/限位/);
  expect(()=>evaluateRevoluteSkeletonForwardKinematics({...base,actuators:[{...actuator,joint_id:"missing"}]})).toThrow(/未绑定/);
  expect(()=>evaluateRevoluteSkeletonForwardKinematics({...base,actuators:[{...actuator,angle_radians:0,axis_local:{x:0,y:0,z:0}}]})).toThrow(/旋转轴/);
 });
});
