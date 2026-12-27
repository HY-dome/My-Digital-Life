import {describe,expect,it} from "vitest";
import {stepRevoluteChainMuscleDynamics} from "./human-revolute-chain-muscle-dynamics";
import type {JointMuscleTorqueResult} from "./human-joint-muscle-torque";
const zeroMuscle:JointMuscleTorqueResult={joint_id:"hip",net_torque_newton_meters:0,positive_torque_newton_meters:0,negative_torque_newton_meters:0,contributions:[],model_status:"sandbox_estimate",assumptions:["test"]};
describe("PD控制器接入旋转关节链动力学",()=>{
 it("将目标角度反馈控制力矩加入广义力并推进关节状态",()=>{
  const result=stepRevoluteChainMuscleDynamics({
   joints:[{joint_id:"hip",parent_joint_id:null,origin_world_m:{x:0,y:0,z:0},axis_world:{x:0,y:0,z:1}}],
   bodies:[{body_id:"thigh",attached_joint_id:"hip",center_of_mass_world_m:{x:1,y:0,z:0},mass_kg:2,inertia_world_kg_m2:{xx:0.5,xy:0,xz:0,yy:0.5,yz:0,zz:0.5}}],
   joint_muscle_torques:[zeroMuscle],generalized_position_radians:[0],generalized_velocity_radians_per_second:[0],elapsed_seconds:0.01,
   control_targets:[{joint_id:"hip",target_angle_radians:0.5,proportional_gain_newton_meter_per_radian:10,
    derivative_gain_newton_meter_second_per_radian:1,maximum_torque_newton_meters:100,minimum_angle_radians:-1,maximum_angle_radians:1}]
  });
  expect(result.generalized_control_torque_newton_meters).toEqual([5]);
  expect(result.net_generalized_force).toEqual([5]);
  expect(result.generalized_acceleration_per_second_squared[0]).toBeCloseTo(2,12);
  expect(result.generalized_velocity_per_second[0]).toBeCloseTo(0.02,12);
  expect(result.generalized_position[0]).toBeCloseTo(0.0002,12);
 });
});
