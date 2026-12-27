import {describe,expect,it} from "vitest";
import {createRevoluteControlTargetsFromIk} from "./human-revolute-ik-control-targets";
const ik={
 joints:[
  {joint_id:"shoulder",parent_joint_id:null,origin_world_m:{x:0,y:0,z:0},axis_world:{x:0,y:0,z:1}},
  {joint_id:"elbow",parent_joint_id:"shoulder",origin_world_m:{x:1,y:0,z:0},axis_world:{x:0,y:0,z:1}}
 ],
 end_effector_joint_id:"elbow",end_effector_world_m:{x:2,y:0,z:0},target_world_m:{x:1.5,y:0.5,z:0},
 joint_angles_radians:{shoulder:0,elbow:0},
 joint_limits:[{joint_id:"shoulder",minimum_radians:-1.5,maximum_radians:1.5},{joint_id:"elbow",minimum_radians:-1.5,maximum_radians:1.5}]
};
const settings=["shoulder","elbow"].map(joint_id=>({joint_id,minimum_angle_radians:-1.5,maximum_angle_radians:1.5,
 proportional_gain_newton_meter_per_radian:20,derivative_gain_newton_meter_second_per_radian:2,maximum_torque_newton_meters:30}));
describe("逆运动学到关节控制目标适配",()=>{
 it("仅在IK收敛时生成带限位的PD控制目标",()=>{
  const result=createRevoluteControlTargetsFromIk({inverse_kinematics:ik,control_settings:settings});
  expect(result.ready).toBe(true);
  expect(result.control_targets).toHaveLength(2);
  expect(result.control_targets[0].target_angle_radians).toBe(result.inverse_kinematics.joint_angles_radians.shoulder);
  expect(result.execution).toBe("not_executed");
 });
 it("IK未收敛时不生成任何控制目标",()=>{
  const result=createRevoluteControlTargetsFromIk({inverse_kinematics:{...ik,target_world_m:{x:10,y:0,z:0},maximum_iterations:1},control_settings:settings});
  expect(result.ready).toBe(false);
  expect(result.control_targets).toEqual([]);
 });
 it("拒绝重复控制参数",()=>{
  expect(()=>createRevoluteControlTargetsFromIk({inverse_kinematics:ik,control_settings:[settings[0],settings[0]]})).toThrow(/重复/);
 });
});
