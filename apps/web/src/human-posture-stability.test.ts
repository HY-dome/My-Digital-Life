import { describe,expect,it } from "vitest";
import { evaluateHumanPostureStability } from "./human-posture-stability";

const frames=[{segment_id:"torso",position:{x:0,y:1,z:0},orientation:{x:0,y:0,z:0,w:1}},{segment_id:"left-foot",position:{x:-0.2,y:0,z:0},orientation:{x:0,y:0,z:0,w:1}},{segment_id:"right-foot",position:{x:0.2,y:0,z:0},orientation:{x:0,y:0,z:0,w:1}}];
const masses=[{segment_id:"torso",mass_kg:60,center_of_mass_local_m:{x:0,y:0,z:0}}];
const supports=[{contact_id:"heel-left",point_world_m:{x:-0.4,y:0,z:-0.2}},{contact_id:"toe-left",point_world_m:{x:-0.4,y:0,z:0.2}},{contact_id:"toe-right",point_world_m:{x:0.4,y:0,z:0.2}},{contact_id:"heel-right",point_world_m:{x:0.4,y:0,z:-0.2}}];
const base={segment_frames:frames,mass_properties:masses,support_points:supports,ground_point_world_m:{x:0,y:0,z:0},ground_normal_world:{x:0,y:1,z:0},gravity_direction_world:{x:0,y:-1,z:0}};

describe("sandbox whole-body posture stability",()=>{
  it("projects whole-body COM along gravity and computes positive support margin",()=>{
    const result=evaluateHumanPostureStability(base);
    expect(result.total_mass_kg).toBe(60);
    expect(result.center_of_mass_world_m).toEqual({x:0,y:1,z:0});
    expect(result.projected_center_of_mass_world_m.y).toBeCloseTo(0,12);
    expect(result.stability).toBe("inside_support_polygon");
    expect(result.stability_margin_m).toBeCloseTo(0.2,12);
  });
  it("detects a projected COM outside the support polygon",()=>{
    const result=evaluateHumanPostureStability({...base,mass_properties:[{...masses[0],center_of_mass_local_m:{x:0.7,y:0,z:0}}]});
    expect(result.stability).toBe("outside_support_polygon");
    expect(result.stability_margin_m).toBeLessThan(0);
  });
  it("does not infer stability from fewer than three non-collinear support points",()=>{
    const result=evaluateHumanPostureStability({...base,support_points:supports.slice(0,2)});
    expect(result.stability).toBe("insufficient_support_geometry");
    expect(result.stability_margin_m).toBeNull();
  });
  it("rejects missing mass frames, invalid mass and gravity parallel to the ground",()=>{
    expect(()=>evaluateHumanPostureStability({...base,mass_properties:[{...masses[0],segment_id:"missing"}]})).toThrow(/未知骨骼段/);
    expect(()=>evaluateHumanPostureStability({...base,mass_properties:[{...masses[0],mass_kg:0}]})).toThrow(/质量必须/);
    expect(()=>evaluateHumanPostureStability({...base,gravity_direction_world:{x:1,y:0,z:0}})).toThrow(/平行/);
  });
});
