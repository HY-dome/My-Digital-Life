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
 it("detects sampled intersections with an obstacle AABB",()=>{
  const blocked=createHumanSwingFootTrajectory({...base,obstacles:[{obstacle_id:"crate",min_world_m:{x:0.2,y:0.08,z:-0.1},max_world_m:{x:0.3,y:0.16,z:0.1}}]});
  expect(blocked.collision_check.status).toBe("sampled_collision");
  expect(blocked.collision_check.collisions.some(item=>item.obstacle_id==="crate")).toBe(true);
  const clear=createHumanSwingFootTrajectory({...base,obstacles:[{obstacle_id:"far",min_world_m:{x:1,y:1,z:1},max_world_m:{x:2,y:2,z:2}}]});
  expect(clear.collision_check.status).toBe("clear_at_samples");
 });
 it("detects an obstacle between samples with conservative segment checks",()=>{
  const r=createHumanSwingFootTrajectory({...base,sample_count:3,foot_clearance_radius_m:0,obstacles:[{obstacle_id:"between",min_world_m:{x:0.11,y:0.045,z:-0.01},max_world_m:{x:0.14,y:0.075,z:0.01}}]});
  expect(r.collision_check.status).toBe("possible_segment_collision");
  expect(r.collision_check.collisions.some(item=>item.check==="conservative_segment"&&item.obstacle_id==="between")).toBe(true);
 });
 it("rejects excessive obstacle counts",()=>{
  const obstacles=Array.from({length:257},(_,i)=>({obstacle_id:"o"+i,min_world_m:{x:2,y:2,z:2},max_world_m:{x:3,y:3,z:3}}));
  expect(()=>createHumanSwingFootTrajectory({...base,obstacles})).toThrow(/不能超过256/);
 });
 it("rejects malformed obstacle boxes and clearance radius",()=>{
  expect(()=>createHumanSwingFootTrajectory({...base,obstacles:[{obstacle_id:"bad",min_world_m:{x:1,y:0,z:0},max_world_m:{x:0,y:1,z:1}}]})).toThrow(/包围盒/);
  expect(()=>createHumanSwingFootTrajectory({...base,foot_clearance_radius_m:0.3})).toThrow(/碰撞检测半径/);
 });
 it("rejects invalid timing, lift, samples and zero normal",()=>{
  expect(()=>createHumanSwingFootTrajectory({...base,duration_seconds:0.1})).toThrow(/持续时间/);
  expect(()=>createHumanSwingFootTrajectory({...base,lift_height_m:0.6})).toThrow(/抬脚高度/);
  expect(()=>createHumanSwingFootTrajectory({...base,sample_count:2})).toThrow(/采样数/);
  expect(()=>createHumanSwingFootTrajectory({...base,ground_normal_world:{x:0,y:0,z:0}})).toThrow(/地面法线/);
 });
});
