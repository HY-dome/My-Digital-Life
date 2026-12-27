import {describe,expect,it} from "vitest";
import {createTimestampedRigFrameFromRevolutePose} from "./human-revolute-simulation-rig-frame";
const identity={x:0,y:0,z:0,w:1};
const skeleton=[
 {joint_id:"root",parent_joint_id:null,local_position_m:{x:0,y:0,z:0},local_orientation:identity},
 {joint_id:"hip",parent_joint_id:"root",local_position_m:{x:1,y:0,z:0},local_orientation:identity}
];
const names={root:"pelvis",hip:"thigh"};
describe("模拟关节姿态到渲染骨架帧适配",()=>{
 it("将局部姿态转换为带时间戳的Rig帧",()=>{
  const frame=createTimestampedRigFrameFromRevolutePose({timestampMs:100,skeleton,rig_joint_names:names,
   actuators:[{joint_id:"hip",axis_local:{x:0,y:0,z:1},angle_radians:Math.PI/2,minimum_angle_radians:-Math.PI,maximum_angle_radians:Math.PI}]});
  expect(frame.timestampMs).toBe(100);
  expect(frame.skeleton.joints[0].name).toBe("pelvis");
  expect(frame.skeleton.joints[1].parentIndex).toBe(0);
  expect(frame.skeleton.joints[1].quaternion[2]).toBeCloseTo(Math.SQRT1_2,8);
  expect(frame.skeleton.joints[1].quaternion[3]).toBeCloseTo(Math.SQRT1_2,8);
 });
 it("拒绝缺失、重复名称映射和越限角度",()=>{
  const base={timestampMs:100,skeleton,rig_joint_names:names,actuators:[]};
  expect(()=>createTimestampedRigFrameFromRevolutePose({...base,rig_joint_names:{root:"pelvis"}})).toThrow(/映射/);
  expect(()=>createTimestampedRigFrameFromRevolutePose({...base,rig_joint_names:{root:"same",hip:"same"}})).toThrow(/映射/);
  expect(()=>createTimestampedRigFrameFromRevolutePose({...base,actuators:[{joint_id:"hip",axis_local:{x:0,y:0,z:1},angle_radians:2,minimum_angle_radians:-1,maximum_angle_radians:1}]})).toThrow(/限位/);
 });
});
