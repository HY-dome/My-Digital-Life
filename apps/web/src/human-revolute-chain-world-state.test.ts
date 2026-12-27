import {describe,expect,it} from "vitest";
import {buildRevoluteChainWorldStateFromSkeletonPose} from "./human-revolute-chain-world-state";
const identity={x:0,y:0,z:0,w:1};
const skeleton=[
 {joint_id:"root",parent_joint_id:null,local_position_m:{x:0,y:0,z:0},local_orientation:identity},
 {joint_id:"hip",parent_joint_id:"root",local_position_m:{x:1,y:0,z:0},local_orientation:identity},
 {joint_id:"knee",parent_joint_id:"hip",local_position_m:{x:1,y:0,z:0},local_orientation:identity}
];
const actuators=[
 {joint_id:"root",axis_local:{x:0,y:0,z:1},angle_radians:0,minimum_angle_radians:-Math.PI,maximum_angle_radians:Math.PI},
 {joint_id:"hip",axis_local:{x:0,y:0,z:1},angle_radians:Math.PI/2,minimum_angle_radians:-Math.PI,maximum_angle_radians:Math.PI},
 {joint_id:"knee",axis_local:{x:0,y:0,z:1},angle_radians:0,minimum_angle_radians:-Math.PI,maximum_angle_radians:Math.PI}
];
const body={body_id:"thigh",attached_joint_id:"hip",center_of_mass_local_m:{x:0.5,y:0,z:0},mass_kg:5,inertia_local_kg_m2:{xx:1,xy:0,xz:0,yy:2,yz:0,zz:3}};
describe("骨骼姿态到关节链世界状态适配",()=>{
 it("按当前姿态更新关节世界轴、原点、刚体质心和惯性张量",()=>{
  const result=buildRevoluteChainWorldStateFromSkeletonPose({skeleton,actuators,bodies:[body]});
  expect(result.joints[1].origin_world_m.x).toBeCloseTo(1,8);
  expect(result.joints[1].axis_world.z).toBeCloseTo(1,8);
  expect(result.bodies[0].center_of_mass_world_m.x).toBeCloseTo(1,8);
  expect(result.bodies[0].center_of_mass_world_m.y).toBeCloseTo(0.5,8);
  expect(result.bodies[0].inertia_world_kg_m2.xx).toBeCloseTo(2,8);
  expect(result.bodies[0].inertia_world_kg_m2.yy).toBeCloseTo(1,8);
  expect(result.execution).toBe("not_executed");
 });
 it("拒绝无效的关节顺序、刚体附着和质量",()=>{
  expect(()=>buildRevoluteChainWorldStateFromSkeletonPose({skeleton,actuators,bodies:[body],generalized_coordinate_order:["hip"]})).toThrow(/一一对应/);
  expect(()=>buildRevoluteChainWorldStateFromSkeletonPose({skeleton,actuators,bodies:[{...body,attached_joint_id:"missing"}]})).toThrow(/附着关节/);
  expect(()=>buildRevoluteChainWorldStateFromSkeletonPose({skeleton,actuators,bodies:[{...body,mass_kg:0}]})).toThrow(/质量/);
 });
 it("将非执行骨骼节点折叠到最近动力学祖先并更新其质心",()=>{
  const expanded=[
   {joint_id:"pelvis",parent_joint_id:null,local_position_m:{x:0,y:0,z:0},local_orientation:identity},
   {joint_id:"hip",parent_joint_id:"pelvis",local_position_m:{x:1,y:0,z:0},local_orientation:identity},
   {joint_id:"helper",parent_joint_id:"hip",local_position_m:{x:0.2,y:0,z:0},local_orientation:identity},
   {joint_id:"knee",parent_joint_id:"helper",local_position_m:{x:0.8,y:0,z:0},local_orientation:identity}
  ];
  const selected=[
   {joint_id:"hip",axis_local:{x:0,y:0,z:1},angle_radians:0,minimum_angle_radians:-Math.PI,maximum_angle_radians:Math.PI},
   {joint_id:"knee",axis_local:{x:0,y:0,z:1},angle_radians:0,minimum_angle_radians:-Math.PI,maximum_angle_radians:Math.PI}
  ];
  const result=buildRevoluteChainWorldStateFromSkeletonPose({skeleton:expanded,actuators:selected,bodies:[{...body,attached_joint_id:"helper"}]});
  expect(result.joints[0].parent_joint_id).toBeNull();
  expect(result.joints[1].parent_joint_id).toBe("hip");
  expect(result.bodies[0].attached_joint_id).toBe("hip");
  expect(result.bodies[0].center_of_mass_world_m.x).toBeCloseTo(1.7,8);
 });
});
