import {describe,expect,it} from "vitest";
import {projectRevoluteDynamicsStateToSkeletonPose} from "./human-revolute-dynamics-skeleton-pose";
const identity={x:0,y:0,z:0,w:1};
const skeleton=[
 {joint_id:"root",parent_joint_id:null,local_position_m:{x:0,y:0,z:0},local_orientation:identity},
 {joint_id:"hip",parent_joint_id:"root",local_position_m:{x:1,y:0,z:0},local_orientation:identity},
 {joint_id:"hand",parent_joint_id:"hip",local_position_m:{x:1,y:0,z:0},local_orientation:identity}
];
const actuator={joint_id:"hip",axis_local:{x:0,y:0,z:1},minimum_angle_radians:-Math.PI,maximum_angle_radians:Math.PI};
const base={skeleton,generalized_coordinate_order:["hip"],generalized_position_radians:[Math.PI/2],actuators:[actuator],
 end_effector_joint_id:"hand",end_effector_local_offset_m:{x:0,y:0,z:0}};
describe("动力学状态到骨骼姿态适配",()=>{
 it("将关节状态映射到骨骼并验证世界关节轴与原点",()=>{
  const result=projectRevoluteDynamicsStateToSkeletonPose({...base,dynamics_joints:[{joint_id:"hip",parent_joint_id:"root",origin_world_m:{x:1,y:0,z:0},axis_world:{x:0,y:0,z:1}}]});
  expect(result.end_effector_world_m.x).toBeCloseTo(1,8);
  expect(result.end_effector_world_m.y).toBeCloseTo(1,8);
  expect(result.dynamics_skeleton_consistency.status).toBe("consistent");
  expect(result.execution).toBe("not_executed");
 });
 it("拒绝动力学关节原点或世界轴与骨骼姿态不一致",()=>{
  const baseJoint={joint_id:"hip",parent_joint_id:"root",origin_world_m:{x:1,y:0,z:0},axis_world:{x:0,y:0,z:1}};
  expect(()=>projectRevoluteDynamicsStateToSkeletonPose({...base,dynamics_joints:[{...baseJoint,origin_world_m:{x:1.1,y:0,z:0}}]})).toThrow(/原点/);
  expect(()=>projectRevoluteDynamicsStateToSkeletonPose({...base,dynamics_joints:[{...baseJoint,axis_world:{x:1,y:0,z:0}}]})).toThrow(/旋转轴/);
 });
 it("拒绝动力学和骨骼关节层级不一致",()=>{
  expect(()=>projectRevoluteDynamicsStateToSkeletonPose({...base,dynamics_joints:[{joint_id:"hip",parent_joint_id:null,origin_world_m:{x:1,y:0,z:0},axis_world:{x:0,y:0,z:1}}]})).toThrow(/父子层级/);
 });
});
