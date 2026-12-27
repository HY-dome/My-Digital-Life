import { describe,expect,it } from "vitest";
import { solveSeriesElasticMuscle,solveSeriesElasticMuscleFromTendonPath,type SeriesElasticMuscleInput } from "./human-muscle-tendon-series-elastic";

const base:SeriesElasticMuscleInput={
  parameters:{maximum_isometric_force_newtons:1000,optimal_fiber_length_m:0.1,active_length_width:0.5,passive_slack_length_ratio:1.05,passive_stiffness:3,maximum_eccentric_force_ratio:1.4,eccentric_saturation_velocity_ratio:1,concentric_hill_shape:0.25,pennation_angle_radians:0.1,tendon_force_transmission:1,tendon_slack_length_m:0.2,tendon_strain_at_max_isometric_force:0.05,tendon_curve_shape:3},
  musculotendon_length_m:0.31,activation:0.5,previous_fiber_length_m:0.1,elapsed_seconds:0.01
};

describe("series-elastic tendon and fiber equilibrium",()=>{
  it("solves tendon and projected fiber force equilibrium",()=>{
    const result=solveSeriesElasticMuscle(base);
    expect(result.tendon_force_newtons).toBeCloseTo(result.projected_fiber_force_newtons,3);
    expect(result.equilibrium_residual_newtons).toBeLessThan(0.01);
    expect(result.tendon_length_m+result.fiber_length_m*result.pennation_projection).toBeCloseTo(base.musculotendon_length_m,10);
    expect(result.normalized_fiber_length).toBeCloseTo(result.fiber_length_m/0.1,12);
    expect(result.normalized_shortening_velocity).toBeCloseTo((base.previous_fiber_length_m-result.fiber_length_m)/base.elapsed_seconds/0.1,10);
    expect(result.iterations).toBeLessThanOrEqual(81);
  });

  it("changes fiber/tendon partition when activation changes",()=>{
    const low=solveSeriesElasticMuscle({...base,activation:0.2});
    const high=solveSeriesElasticMuscle({...base,activation:0.8});
    expect(high.tendon_force_newtons).toBeGreaterThan(low.tendon_force_newtons);
    expect(high.fiber_length_m).not.toBeCloseTo(low.fiber_length_m,5);
  });



  it("feeds a valid tendon path polyline length into the series-elastic solver",()=>{
    const result=solveSeriesElasticMuscleFromTendonPath(
      {parameters:base.parameters,activation:base.activation,previous_fiber_length_m:base.previous_fiber_length_m,elapsed_seconds:base.elapsed_seconds},
      {status:"continuous_face_corridor_candidate",path_points_m:[[0,0,0],[0.15,0,0],[0.31,0,0]]},
    );
    expect(result.musculotendon_path_length_m).toBeCloseTo(0.31,12);
    expect(result.tendon_path_geometry_status).toBe("continuous_face_corridor_candidate");
    expect(result.tendon_force_newtons).toBeCloseTo(result.projected_fiber_force_newtons,3);
  });

  it("accepts the unified corridor result and preserves incomplete-search metadata",()=>{
    const result=solveSeriesElasticMuscleFromTendonPath(
      {parameters:base.parameters,activation:base.activation,previous_fiber_length_m:base.previous_fiber_length_m,elapsed_seconds:base.elapsed_seconds},
      {status:"generated_corridor_path_candidate",search_complete:false,selected_candidate:{status:"continuous_face_corridor_candidate",path_points_m:[[0,0,0],[0.31,0,0]]}},
    );
    expect(result.musculotendon_path_length_m).toBeCloseTo(0.31,12);
    expect(result.tendon_path_search_complete).toBe(false);
  });

  it("rejects failed or malformed tendon path candidates",()=>{
    const input={parameters:base.parameters,activation:base.activation,previous_fiber_length_m:base.previous_fiber_length_m,elapsed_seconds:base.elapsed_seconds};
    expect(()=>solveSeriesElasticMuscleFromTendonPath(input,{status:"no_corridor_candidate"} as never)).toThrow(/状态不受支持/);
    expect(()=>solveSeriesElasticMuscleFromTendonPath(input,{status:"discrete_mesh_edge_candidate",path_points_m:[[0,0,0],[Number.NaN,0,0]]})).toThrow(/有限数值/);
  });

  it("rejects invalid inputs and impossible equilibrium instead of fabricating a state",()=>{
    expect(()=>solveSeriesElasticMuscle({...base,activation:1.1})).toThrow(/激活比例/);
    expect(()=>solveSeriesElasticMuscle({...base,elapsed_seconds:0})).toThrow(/时间步长/);
    expect(()=>solveSeriesElasticMuscle({...base,musculotendon_length_m:0.01})).toThrow(/不存在可括定/);
  });
});