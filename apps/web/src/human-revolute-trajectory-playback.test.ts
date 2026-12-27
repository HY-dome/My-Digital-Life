import {describe,expect,it} from "vitest";
import {createTimestampedRigFramesFromTrajectory} from "./human-revolute-trajectory-playback";
const identity={x:0,y:0,z:0,w:1};
const skeleton=[{joint_id:"root",parent_joint_id:null,local_position_m:{x:0,y:0,z:0},local_orientation:identity}];
const actuators=[{joint_id:"root",axis_local:{x:0,y:0,z:1},angle_radians:0,minimum_angle_radians:-1,maximum_angle_radians:1}];
describe("轨迹到时间戳Rig播放帧适配",()=>{
 it("按每帧积分时长生成严格递增的渲染时间戳",()=>{
  const result=createTimestampedRigFramesFromTrajectory({trajectory_status:"completed",start_timestamp_ms:1000,skeleton,actuators,rig_joint_names:{root:"pelvis"},
   trajectory_frames:[{generalized_position_radians:[0.1]},{generalized_position_radians:[0.2]}],
   elapsed_seconds_per_frame:[0.01,0.02]});
  expect(result.frames).toHaveLength(2);
  expect(result.frames[0].timestampMs).toBeCloseTo(1010,8);
  expect(result.frames[1].timestampMs).toBeCloseTo(1030,8);
  expect(result.frames[1].skeleton.joints[0].quaternion[2]).toBeCloseTo(Math.sin(0.1),8);
 });
 it("拒绝关节维度不匹配和超出播放范围的时间步",()=>{
  const base={trajectory_status:"completed" as const,start_timestamp_ms:0,skeleton,actuators,rig_joint_names:{root:"pelvis"}};
  expect(()=>createTimestampedRigFramesFromTrajectory({...base,trajectory_status:"aborted",trajectory_frames:[{generalized_position_radians:[0]}],elapsed_seconds_per_frame:[0.01]})).toThrow(/完整完成/);
  expect(()=>createTimestampedRigFramesFromTrajectory({...base,trajectory_frames:[{generalized_position_radians:[]}],elapsed_seconds_per_frame:[0.01]})).toThrow(/维度/);
  expect(()=>createTimestampedRigFramesFromTrajectory({...base,trajectory_frames:[{generalized_position_radians:[0]}],elapsed_seconds_per_frame:[0.5]})).toThrow(/时间步/);
  expect(()=>createTimestampedRigFramesFromTrajectory({...base,trajectory_frames:[{generalized_position_radians:[0]}],elapsed_seconds_per_frame:[0.03]})).toThrow(/0.0001到0.02秒/);
  expect(()=>createTimestampedRigFramesFromTrajectory({...base,trajectory_frames:[{generalized_position_radians:[0]}],elapsed_seconds_per_frame:[0.00005]})).toThrow(/0.0001到0.02秒/);
 });
});
