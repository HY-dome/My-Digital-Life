import {describe,expect,it} from "vitest";
import {planHumanBalanceRecoveryStep} from "./human-balance-recovery-step";
const base={capture_point_world_m:{x:0.8,y:0,z:0},left_foot_world_m:{x:-0.15,y:0,z:0},right_foot_world_m:{x:0.15,y:0,z:0},
 support_side:"left" as const,ground_point_world_m:{x:0,y:0,z:0},ground_normal_world:{x:0,y:1,z:0},max_step_distance_m:0.5};
describe("sandbox balance recovery foot placement",()=>{
 it("selects the non-support foot and targets the ground-projected capture point",()=>{
  const result=planHumanBalanceRecoveryStep(base);
  expect(result.status).toBe("bounded_step");expect(result.swing_side).toBe("right");
  expect(result.target_foot_world_m?.x).toBeCloseTo(0.65,10);
  expect(result.target_foot_world_m?.y).toBeCloseTo(0,10);
  expect(result.planned_distance_m).toBeCloseTo(0.5,10);
  expect(result.unreached_distance_m).toBeCloseTo(0.15,10);
  expect(result.execution).toBe("not_executed");
 });
 it("chooses the left foot when the right foot is the support",()=>{
  const result=planHumanBalanceRecoveryStep({...base,support_side:"right",capture_point_world_m:{x:-0.8,y:0,z:0}});
  expect(result.swing_side).toBe("left");expect(result.target_foot_world_m?.x).toBeLessThan(-0.15);
 });
 it("does not schedule a step for a negligible correction",()=>{
  const result=planHumanBalanceRecoveryStep({...base,capture_point_world_m:{x:0.17,y:0,z:0}});
  expect(result.status).toBe("no_step_needed");expect(result.target_foot_world_m).toBeNull();
 });
 it("projects the target onto an inclined ground plane",()=>{
  const result=planHumanBalanceRecoveryStep({...base,capture_point_world_m:{x:0.8,y:0.8,z:0},ground_normal_world:{x:0, y:Math.SQRT1_2,z:Math.SQRT1_2}});
  expect(result.target_foot_world_m?.y).toBeCloseTo(-(result.target_foot_world_m?.z??0),8);
 });
 it("rejects invalid geometry and unsafe step bounds",()=>{
  expect(()=>planHumanBalanceRecoveryStep({...base,ground_normal_world:{x:0,y:0,z:0}})).toThrow(/地面法线/);
  expect(()=>planHumanBalanceRecoveryStep({...base,max_step_distance_m:3})).toThrow(/最大迈步距离/);
  expect(()=>planHumanBalanceRecoveryStep({...base,min_step_distance_m:0.5})).toThrow(/最小迈步距离/);
  expect(()=>planHumanBalanceRecoveryStep({...base,support_side:"unknown" as "left"})).toThrow(/支撑侧/);
 });
});
