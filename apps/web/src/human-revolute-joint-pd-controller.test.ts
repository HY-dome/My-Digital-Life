import {describe,expect,it} from "vitest";
import {calculateRevoluteJointControlTorques} from "./human-revolute-joint-pd-controller";
const target={joint_id:"hip",target_angle_radians:1,target_angular_velocity_radians_per_second:0,
 proportional_gain_newton_meter_per_radian:20,derivative_gain_newton_meter_second_per_radian:2,
 maximum_torque_newton_meters:5,minimum_angle_radians:-1.5,maximum_angle_radians:1.5};
describe("旋转关节PD控制器",()=>{
 it("根据角度误差和速度反馈计算并限幅控制力矩",()=>{
  const result=calculateRevoluteJointControlTorques({generalized_coordinate_order:["hip","knee"],
   generalized_position_radians:[0.2,0],generalized_velocity_radians_per_second:[-0.5,0],targets:[target]});
  expect(result.generalized_control_torque_newton_meters).toEqual([5,0]);
  expect(result.joint_diagnostics[0].torque_saturated).toBe(true);
  expect(result.joint_diagnostics[0].position_error_radians).toBeCloseTo(0.8,12);
  expect(result.execution).toBe("not_executed");
 });
 it("不饱和时按PD公式输出",()=>{
  const result=calculateRevoluteJointControlTorques({generalized_coordinate_order:["hip"],
   generalized_position_radians:[0.5],generalized_velocity_radians_per_second:[0.25],
   targets:[{...target,maximum_torque_newton_meters:100}]});
  expect(result.generalized_control_torque_newton_meters[0]).toBeCloseTo(9.5,12);
 });
 it("拒绝未知关节、重复目标和越限角度",()=>{
  const base={generalized_coordinate_order:["hip"],generalized_position_radians:[0],generalized_velocity_radians_per_second:[0],targets:[target]};
  expect(()=>calculateRevoluteJointControlTorques({...base,targets:[{...target,joint_id:"unknown"}]})).toThrow(/未知关节/);
  expect(()=>calculateRevoluteJointControlTorques({...base,targets:[target,target]})).toThrow(/重复/);
  expect(()=>calculateRevoluteJointControlTorques({...base,targets:[{...target,target_angle_radians:2}]})).toThrow(/限位/);
 });
});
