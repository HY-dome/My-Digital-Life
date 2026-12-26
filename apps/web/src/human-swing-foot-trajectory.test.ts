import {describe,expect,it} from "vitest";
import {createHumanSwingFootTrajectory} from "./human-swing-foot-trajectory";
const base={start_foot_world_m:{x:0,y:0,z:0},target_foot_world_m:{x:0.5,y:0,z:0},ground_normal_world:{x:0,y:1,z:0},duration_seconds:0.8,lift_height_m:0.12,sample_count: nine()};
function nine(){return 9;}
describe("sandbox swing foot trajectory",()=>{
 it("starts and ends exactly at foot positions with zero endpoint velocity",()=>{
  const r=createHumanSwingFootTrajectory(base),first=r.points[0],last=r.points.at(-1)!;
  expect(first.position_world_m).toEqual(base.start_foot_world_m);expect(last.position_world_m).toEqual(base.target_foot_world_m);
  expect(first.velocity_world_mps.x).toBeCloseTo(0,10);expect(first.velocity_world_mps.y).toBeCloseTo(0,10);
  expect(last.velocity_world_mps.x).toBeCloseTo(0,10);expect(last.velocity_world_mps.y).toBeCloseTo(0,10);
  expect(r.execution).toBe("not_executed");
 });
 it("reaches the requested lift height halfway through",()=>{
  const r=createHumanSwingFootTrajectory({...base,sample_count:5});
  expect(r.points[2].position_world_m.y).toBeCloseTo(0.12,10);
  expect(r.points[0].position_world_m.y).toBe(0);expect(r.points[4].position_world_m.y).toBe(0);
 });
 it("follows an inclined ground normal",()=>{
  const r=createHumanSwingFootTrajectory({...base,ground_normal_world:{x:0,y:Math.SQRT1_2,z:Math.SQRT1_2},sample_count:5});
  expect(r.points[2].position_world_m.y).toBeCloseTo(r.points[2].position_world_m.z,10);
 });
 it("rejects invalid timing, lift, samples and zero normal",()=>{
  expect(()=>createHumanSwingFootTrajectory({...base,duration_seconds:0.1})).toThrow(/持续时间/);
  expect(()=>createHumanSwingFootTrajectory({...base,lift_height_m:0.6})).toThrow(/抬脚高度/);
  expect(()=>createHumanSwingFootTrajectory({...base,sample_count:2})).toThrow(/采样数/);
  expect(()=>createHumanSwingFootTrajectory({...base,ground_normal_world:{x:0,y:0,z:0}})).toThrow(/地面法线/);
 });
});
