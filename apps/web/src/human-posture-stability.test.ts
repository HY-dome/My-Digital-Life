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
  it("rejects support points outside the ground plane and duplicate contact identifiers",()=>{
    const elevated=supports.map((point,index)=>index===0?{...point,point_world_m:{...point.point_world_m,y:0.001}}:point);
    expect(()=>evaluateHumanPostureStability({...base,support_points:elevated})).toThrow(/同一地面平面/);
    const duplicate=supports.map((point,index)=>index===0?point:{...point,contact_id:"heel-left"});
    expect(()=>evaluateHumanPostureStability({...base,support_points:duplicate})).toThrow(/不能为空或重复/);
  });
  it("does not infer stability from fewer than three non-collinear support points",()=>{
    const result=evaluateHumanPostureStability({...base,support_points:supports.slice(0,2)});
    expect(result.stability).toBe("insufficient_support_geometry");
    expect(result.stability_margin_m).toBeNull();
  });
  it("projects COM and the support polygon consistently on an inclined ground plane",()=>{
    const normal={x:0,y:Math.SQRT1_2,z:Math.SQRT1_2};
    const u={x:0,y:Math.SQRT1_2,z:-Math.SQRT1_2};
    const v={x:-1,y:0,z:0};
    const point=(a:number,b:number)=>({x:u.x*a+v.x*b,y:u.y*a+v.y*b,z:u.z*a+v.z*b});
    const result=evaluateHumanPostureStability({...base,ground_normal_world:normal,
      support_points:[{contact_id:"a",point_world_m:point(-0.2,-0.4)},{contact_id:"b",point_world_m:point(0.2,-0.4)},
        {contact_id:"c",point_world_m:point(0.2,0.4)},{contact_id:"d",point_world_m:point(-0.2,0.4)}]});
    expect(result.stability).toBe("inside_support_polygon");
    expect(result.projected_center_of_mass_world_m.y+result.projected_center_of_mass_world_m.z).toBeCloseTo(0,10);
    expect(result.support_polygon_world_m.every(p=>Math.abs(p.y+p.z)<1e-10)).toBe(true);
  });
  it("treats near-collinear support contacts as insufficient geometry",()=>{
    const result=evaluateHumanPostureStability({...base,support_points:[
      {contact_id:"left",point_world_m:{x:-0.4,y:0,z:0}},
      {contact_id:"middle",point_world_m:{x:0,y:0,z:1e-12}},
      {contact_id:"right",point_world_m:{x:0.4,y:0,z:0}}
    ]});
    expect(result.stability).toBe("insufficient_support_geometry");
    expect(result.stability_margin_m).toBeNull();
  });
  it("keeps support geometry classification consistent across small and large model scales",()=>{
    for(const scale of [1e-6,1,1e3]){
      const scaledFrames=frames.map(frame=>({...frame,position:{x:frame.position.x*scale,y:frame.position.y*scale,z:frame.position.z*scale}}));
      const scaledMasses=masses.map(item=>({...item,center_of_mass_local_m:{x:item.center_of_mass_local_m.x*scale,y:item.center_of_mass_local_m.y*scale,z:item.center_of_mass_local_m.z*scale}}));
      const scaledSupports=supports.map(item=>({...item,point_world_m:{x:item.point_world_m.x*scale,y:item.point_world_m.y*scale,z:item.point_world_m.z*scale}}));
      const result=evaluateHumanPostureStability({...base,segment_frames:scaledFrames,mass_properties:scaledMasses,support_points:scaledSupports,
        ground_point_world_m:{x:0,y:0,z:0}});
      expect(result.stability).toBe("inside_support_polygon");
      expect(result.stability_margin_m).toBeCloseTo(0.2*scale,Math.max(0,Math.floor(-Math.log10(scale))+7));
    }
  });
  it("rejects missing mass frames, invalid mass and gravity parallel to the ground",()=>{
    expect(()=>evaluateHumanPostureStability({...base,mass_properties:[{...masses[0],segment_id:"missing"}]})).toThrow(/未知骨骼段/);
    expect(()=>evaluateHumanPostureStability({...base,mass_properties:[{...masses[0],mass_kg:0}]})).toThrow(/质量必须/);
    expect(()=>evaluateHumanPostureStability({...base,gravity_direction_world:{x:1,y:0,z:0}})).toThrow(/平行/);
  });
  it("estimates a dynamic capture point from horizontal COM velocity",()=>{
    const result=evaluateHumanPostureStability({...base,center_of_mass_velocity_world_mps:{x:2,y:0,z:0}});
    expect(result.dynamic_balance?.stability).toBe("outside_capture_region");
    expect(result.dynamic_balance?.capture_point_world_m?.x).toBeGreaterThan(0.2);
    expect(result.dynamic_balance && "natural_frequency_rad_s" in result.dynamic_balance ? result.dynamic_balance.natural_frequency_rad_s : null).toBeCloseTo(Math.sqrt(9.81),8);
  });
  it("keeps a stationary COM capture point at the static projection",()=>{
    const result=evaluateHumanPostureStability({...base,center_of_mass_velocity_world_mps:{x:0,y:0,z:0}});
    expect(result.dynamic_balance?.stability).toBe("inside_capture_region");
    expect(result.dynamic_balance?.capture_point_world_m?.x).toBeCloseTo(0,12);
  });
  it("reports insufficient dynamic support geometry instead of guessing",()=>{
    const result=evaluateHumanPostureStability({...base,support_points:supports.slice(0,2),center_of_mass_velocity_world_mps:{x:0.2,y:0,z:0}});
    expect(result.dynamic_balance?.stability).toBe("insufficient_support_geometry");
    expect(result.dynamic_balance?.capture_point_world_m).toBeNull();
  });
  it("rejects invalid gravity magnitude and marks nonphysical COM height",()=>{
    expect(()=>evaluateHumanPostureStability({...base,center_of_mass_velocity_world_mps:{x:0,y:0,z:0},gravity_magnitude_mps2:0})).toThrow(/重力加速度/);
    const result=evaluateHumanPostureStability({...base,mass_properties:[{...masses[0],center_of_mass_local_m:{x:0,y:-1,z:0}}],center_of_mass_velocity_world_mps:{x:0,y:0,z:0}});
    expect(result.dynamic_balance?.stability).toBe("invalid_com_height");
  });

});