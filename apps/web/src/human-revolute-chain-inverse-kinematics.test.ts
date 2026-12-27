import {describe,expect,it} from "vitest";
import {solveRevoluteChainInverseKinematics} from "./human-revolute-chain-inverse-kinematics";
import type {RevoluteJointWorldDefinition} from "./human-revolute-joint-jacobian";
const joints:RevoluteJointWorldDefinition[]=[
 {joint_id:"shoulder",parent_joint_id:null,origin_world_m:{x:0,y:0,z:0},axis_world:{x:0,y:0,z:1}},
 {joint_id:"elbow",parent_joint_id:"shoulder",origin_world_m:{x:1,y:0,z:0},axis_world:{x:0,y:0,z:1}}
];
const limits=[{joint_id:"shoulder",minimum_radians:-1.5,maximum_radians:1.5},{joint_id:"elbow",minimum_radians:-1.5,maximum_radians:1.5}];
const base={joints,end_effector_joint_id:"elbow",end_effector_world_m:{x:2,y:0,z:0},target_world_m:{x:1.5,y:0.5,z:0},joint_angles_radians:{shoulder:0,elbow:0},joint_limits:limits};
describe("旋转关节链逆运动学",()=>{
 it("收敛到可达平面目标并遵守关节限位",()=>{
  const result=solveRevoluteChainInverseKinematics(base);
  expect(result.status).toBe("converged");expect(result.position_error_m).toBeLessThanOrEqual(0.005);
  expect(result.joint_angles_radians.shoulder).toBeGreaterThanOrEqual(-1.5);
  expect(result.joint_angles_radians.elbow).toBeLessThanOrEqual(1.5);
  expect(result.execution).toBe("not_executed");
 });
 it("对不可达目标返回未收敛且不突破限位",()=>{
  const result=solveRevoluteChainInverseKinematics({...base,target_world_m:{x:3,y:0,z:0},maximum_iterations:10});
  expect(result.status).toBe("not_converged");
  expect(result.joint_angles_radians.shoulder).toBeLessThanOrEqual(1.5);
 });
 it("拒绝缺失限位、错误末端关节和无效迭代参数",()=>{
  expect(()=>solveRevoluteChainInverseKinematics({...base,joint_limits:[]})).toThrow(/限位/);
  expect(()=>solveRevoluteChainInverseKinematics({...base,end_effector_joint_id:"missing"})).toThrow(/末端执行器/);
  expect(()=>solveRevoluteChainInverseKinematics({...base,maximum_iterations:500})).toThrow(/迭代次数/);
 });
});
