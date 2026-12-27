import {describe,expect,it} from "vitest";
import {runRevoluteChainTrajectory} from "./human-revolute-chain-trajectory";
const identity={x:0,y:0,z:0,w:1};
const skeleton=[{joint_id:"hip",parent_joint_id:null,local_position_m:{x:0,y:0,z:0},local_orientation:identity}];
const actuators=[{joint_id:"hip",axis_local:{x:0,y:0,z:1},angle_radians:0,minimum_angle_radians:-1.5,maximum_angle_radians:1.5}];
const bodies=[{body_id:"segment",attached_joint_id:"hip",center_of_mass_local_m:{x:0.5,y:0,z:0},mass_kg:2,inertia_local_kg_m2:{xx:0.2,xy:0,xz:0,yy:0.2,yz:0,zz:0.2}}];
const control_settings=[{joint_id:"hip",minimum_angle_radians:-1.5,maximum_angle_radians:1.5,proportional_gain_newton_meter_per_radian:20,derivative_gain_newton_meter_second_per_radian:2,maximum_torque_newton_meters:20}];
const torque={joint_id:"hip",net_torque_newton_meters:0,positive_torque_newton_meters:0,negative_torque_newton_meters:0,contributions:[],model_status:"sandbox_estimate" as const,assumptions:[]};
describe("连续帧旋转关节轨迹闭环",()=>{
 it("跨帧保留状态并完成IK到FK流程",()=>{
  const result=runRevoluteChainTrajectory({skeleton,initial_actuators:actuators,bodies,end_effector_joint_id:"hip",
   end_effector_local_offset_m:{x:1,y:0,z:0},control_settings,
   frames:[{target_world_m:{x:1,y:0,z:0},elapsed_seconds:0.01,joint_muscle_torques:[torque]},
    {target_world_m:{x:1,y:0,z:0},elapsed_seconds:0.01,joint_muscle_torques:[torque]}]});
  expect(result.status).toBe("completed");
  expect(result.completed_frames).toHaveLength(2);
  expect(result.completed_frames.map(frame => frame.elapsed_seconds)).toEqual([0.01, 0.01]);
  expect(result.final_generalized_position_radians[0]).toBeCloseTo(0,8);
  expect(result.execution).toBe("not_executed");
 });
 it("IK未收敛时立即中止且不推进当前帧状态",()=>{
  const result=runRevoluteChainTrajectory({skeleton,initial_actuators:actuators,bodies,end_effector_joint_id:"hip",
   end_effector_local_offset_m:{x:1,y:0,z:0},control_settings,maximum_ik_iterations:1,
   frames:[{target_world_m:{x:0,y:10,z:0},elapsed_seconds:0.01,joint_muscle_torques:[torque]},
    {target_world_m:{x:1,y:0,z:0},elapsed_seconds:0.01,joint_muscle_torques:[torque]}]});
  expect(result.status).toBe("aborted");
  expect(result.failed_frame_index).toBe(0);
  expect(result.completed_frames).toHaveLength(0);
  expect(result.final_generalized_position_radians[0]).toBe(0);
 });
 it("拒绝超出动力学内核范围的时间步且不推进状态",()=>{
  const result=runRevoluteChainTrajectory({skeleton,initial_actuators:actuators,bodies,end_effector_joint_id:"hip",
   end_effector_local_offset_m:{x:1,y:0,z:0},control_settings,
   frames:[{target_world_m:{x:1,y:0,z:0},elapsed_seconds:0.03,joint_muscle_torques:[torque]}]});
  expect(result.status).toBe("aborted");
  expect(result.failed_frame_index).toBe(0);
  expect(result.reason).toMatch(/0.0001到0.02秒/);
  expect(result.completed_frames).toHaveLength(0);
  expect(result.final_generalized_position_radians[0]).toBe(0);
 });
 it("动力学求解抛错时返回结构化中止结果",()=>{
  const result=runRevoluteChainTrajectory({skeleton,initial_actuators:actuators,bodies,end_effector_joint_id:"hip",
   end_effector_local_offset_m:{x:1,y:0,z:0},control_settings,gravity_world_m_per_s2:{x:Number.NaN,y:0,z:0},
   frames:[{target_world_m:{x:1,y:0,z:0},elapsed_seconds:0.01,joint_muscle_torques:[torque]}]});
  expect(result.status).toBe("aborted");
  expect(result.failed_frame_index).toBe(0);
  expect(result.reason ?? "").not.toBe("");
  expect(result.final_generalized_position_radians[0]).toBe(0);
 });
 it("逐帧骨架或 IK 配置异常时返回结构化中止结果",()=>{
  const result=runRevoluteChainTrajectory({skeleton,initial_actuators:actuators,bodies,end_effector_joint_id:"missing",
   end_effector_local_offset_m:{x:1,y:0,z:0},control_settings,
   frames:[{target_world_m:{x:1,y:0,z:0},elapsed_seconds:0.01,joint_muscle_torques:[torque]}]});
  expect(result.status).toBe("aborted");
  expect(result.failed_frame_index).toBe(0);
  expect(result.reason ?? "").not.toBe("");
  expect(result.completed_frames).toHaveLength(0);
  expect(result.final_generalized_position_radians[0]).toBe(0);
 });

 it("第二帧异常时保留第一帧完成状态",()=>{
  const result=runRevoluteChainTrajectory({skeleton,initial_actuators:actuators,bodies,end_effector_joint_id:"hip",
   end_effector_local_offset_m:{x:1,y:0,z:0},control_settings,
   frames:[{target_world_m:{x:1,y:0,z:0},elapsed_seconds:0.01,joint_muscle_torques:[torque]},
    {target_world_m:{x:1,y:0,z:0},elapsed_seconds:0.03,joint_muscle_torques:[torque]}]});
  expect(result.status).toBe("aborted");
  expect(result.failed_frame_index).toBe(1);
  expect(result.completed_frames).toHaveLength(1);
  expect(result.final_generalized_position_radians[0]).toBeCloseTo(0,8);
 });


});
