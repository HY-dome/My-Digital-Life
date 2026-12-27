import { describe,expect,it } from "vitest";
import { stepHumanMuscleBiomechanics } from "./human-muscle-biomechanics-runtime";
import type { HumanMuscleBiomechanicsRuntimeInput } from "./human-muscle-biomechanics-runtime";
import { transformBodyLocalPointToWorld } from "./human-rigid-body-transform";

const parameters={maximum_isometric_force_newtons:1000,optimal_fiber_length_m:0.1,active_length_width:0.5,passive_slack_length_ratio:1.05,passive_stiffness:3,maximum_eccentric_force_ratio:1.4,eccentric_saturation_velocity_ratio:1,concentric_hill_shape:0.25,pennation_angle_radians:0.1,tendon_force_transmission:1};
const base:HumanMuscleBiomechanicsRuntimeInput={
  coordination:{excitation_targets:[{muscle_id:"biceps",excitation:1,estimated_torque_by_joint:[{joint_id:"elbow",torque_newton_meters:10}]}],joint_residuals:[],objective_value:0,iterations:1,model_status:"sandbox_estimate",assumptions:["fixture"]},
  activation_states:[{muscle_id:"biceps",activation:0,parameters:{activation_time_constant_seconds:0.04,deactivation_time_constant_seconds:0.06}}],
  muscle_models:[{muscle_id:"biceps",parameters,state:{normalized_fiber_length:1,normalized_shortening_velocity:0}}],
  topology:[{muscle_id:"biceps",muscle_label:"测试肌肉",origin_bone_ids:["torso"],insertion_bone_ids:["forearm"],spanned_joint_ids:["elbow"],topology_status:"structurally_connected",evidence_relationship_ids:["biceps-origin","biceps-insert","biceps-span"]}],
  anatomy_graph:{schema_version:1,nodes:[{id:"biceps",label:"biceps",structure_type:"muscle",ontology:"fixture",ontology_version:"1",laterality:"unspecified",review_status:"reviewed",reviewer:"test-only",source:{url:"https://example.org/test",title:"测试占位",license:"测试许可",version:"fixture",evidence:"仅用于测试，不代表真实解剖事实"}},{id:"torso",label:"torso",structure_type:"bone",ontology:"fixture",ontology_version:"1",laterality:"unspecified",review_status:"reviewed",reviewer:"test-only",source:{url:"https://example.org/test",title:"测试占位",license:"测试许可",version:"fixture",evidence:"仅用于测试，不代表真实解剖事实"}},{id:"forearm",label:"forearm",structure_type:"bone",ontology:"fixture",ontology_version:"1",laterality:"unspecified",review_status:"reviewed",reviewer:"test-only",source:{url:"https://example.org/test",title:"测试占位",license:"测试许可",version:"fixture",evidence:"仅用于测试，不代表真实解剖事实"}},{id:"elbow",label:"elbow",structure_type:"joint",ontology:"fixture",ontology_version:"1",laterality:"unspecified",review_status:"reviewed",reviewer:"test-only",source:{url:"https://example.org/test",title:"测试占位",license:"测试许可",version:"fixture",evidence:"仅用于测试，不代表真实解剖事实"}}],relationships:[{id:"biceps-origin",from_node:"biceps",relationship:"originates_at",to_node:"torso",review_status:"reviewed",reviewer:"test-only",source:{url:"https://example.org/test",title:"测试占位",license:"测试许可",version:"fixture",evidence:"仅用于测试，不代表真实解剖事实"}},{id:"biceps-insert",from_node:"biceps",relationship:"inserts_at",to_node:"forearm",review_status:"reviewed",reviewer:"test-only",source:{url:"https://example.org/test",title:"测试占位",license:"测试许可",version:"fixture",evidence:"仅用于测试，不代表真实解剖事实"}},{id:"biceps-span",from_node:"biceps",relationship:"spans",to_node:"elbow",review_status:"reviewed",reviewer:"test-only",source:{url:"https://example.org/test",title:"测试占位",license:"测试许可",version:"fixture",evidence:"仅用于测试，不代表真实解剖事实"}}]},
  reviewed_moment_arms:[{muscle_id:"biceps",joint_id:"elbow",signed_moment_arm_m:0.04,review_status:"reviewed",source_url:"https://example.org/test",source_title:"测试占位",source_license:"虚构测试许可",source_evidence:"仅测试数据，不代表人体测量",reviewer:"test",measurement_method:"fixture protocol",population:"test-only fixture",measurement_condition:{joint_angle_radians:0.3,musculotendon_length_m:0.31,joint_angle_tolerance_radians:0.05,musculotendon_length_tolerance_m:0.03}}],
  joint_ids:["elbow"],elapsed_seconds:0.01,
  segments:[{segment_id:"torso",parent_segment_id:null,root_position_world_m:{x:0,y:0,z:0},root_orientation_world:{x:0,y:0,z:0,w:1}},{segment_id:"forearm",parent_segment_id:"torso",parent_anchor_local_m:{x:0,y:0,z:0},child_anchor_local_m:{x:0,y:0,z:0},rest_orientation_parent:{x:0,y:0,z:0,w:1},joint_axis_parent_local:{x:0,y:0,z:1},joint_angle_radians:0.3}],
  attachments:[{muscle_id:"biceps",origin_segment_id:"torso",origin_local_m:{x:0,y:0.2,z:0},insertion_segment_id:"forearm",insertion_local_m:{x:0.31,y:0,z:0}}],
  previous_muscle_kinematics:[],previous_fiber_lengths:[{muscle_id:"biceps",fiber_length_m:0.1}],
  tendon_parameters:[{muscle_id:"biceps",tendon_slack_length_m:0.21,tendon_strain_at_max_isometric_force:0.05,tendon_curve_shape:3}],
  joint_runtime:[{joint_id:"elbow",parameters:{moment_of_inertia_kg_m2:1,rotational_damping_newton_meter_seconds_per_radian:0,minimum_angle_radians:-1,maximum_angle_radians:1},state:{angle_radians:0.3,angular_velocity_radians_per_second:0}}],
  joint_angle_bindings:[{joint_id:"elbow",segment_id:"forearm"}]
};

describe("unified sandbox muscle biomechanics runtime",()=>{
  it("advances geometry, tendon-fiber equilibrium, muscle torque, and joint angle in one step",()=>{
    const result=stepHumanMuscleBiomechanics(base);
    expect(result.kinematics.muscles[0].musculotendon_length_m).toBeGreaterThan(0.2);
    expect(result.muscle_system.series_elastic_solutions).toHaveLength(1);
    expect(result.joint_steps[0].muscle_torque_newton_meters).toBeGreaterThan(0);
    expect(result.next_segments.find(item=>item.segment_id==="forearm")!.joint_angle_radians).toBeGreaterThan(0.3);
    expect(result.next_fiber_lengths[0].fiber_length_m).toBeGreaterThan(0);
    expect(result.next_activation_states[0].activation).toBeGreaterThan(0);
  });

  it("uses an explicitly supplied discrete wrap candidate length in series elasticity and joint pose conditions",()=>{
    const result=stepHumanMuscleBiomechanics({...base,tendon_wrap_path_candidates:[{muscle_id:"biceps",status:"discrete_mesh_edge_candidate",path_length_m:0.316}]});
    expect(result.effective_musculotendon_lengths).toEqual([{muscle_id:"biceps",length_m:0.316,source:"discrete_mesh_edge_candidate"}]);
    expect(result.muscle_system.series_elastic_solutions[0].tendon_length_m+result.muscle_system.series_elastic_solutions[0].fiber_length_m*result.muscle_system.series_elastic_solutions[0].pennation_projection).toBeCloseTo(0.316,8);
  });
  it("rejects unsupported, invalid, duplicate, and unknown wrap candidates",()=>{
    expect(()=>stepHumanMuscleBiomechanics({...base,tendon_wrap_path_candidates:[{muscle_id:"biceps",status:"continuous_geodesic",path_length_m:0.33}]})).toThrow(/状态不可用于长度耦合/);
    expect(()=>stepHumanMuscleBiomechanics({...base,tendon_wrap_path_candidates:[{muscle_id:"biceps",status:"discrete_mesh_edge_candidate",path_length_m:0}]})).toThrow(/长度无效/);
    expect(()=>stepHumanMuscleBiomechanics({...base,tendon_wrap_path_candidates:[{muscle_id:"biceps",status:"discrete_mesh_edge_candidate",path_length_m:0.33},{muscle_id:"biceps",status:"discrete_mesh_edge_candidate",path_length_m:0.34}]})).toThrow(/不能为空或重复/);
    expect(()=>stepHumanMuscleBiomechanics({...base,tendon_wrap_path_candidates:[{muscle_id:"unknown",status:"discrete_mesh_edge_candidate",path_length_m:0.33}]})).toThrow(/未知肌肉/);
  });

  it("carries all next-step states forward and updates muscle geometry",()=>{
    const first=stepHumanMuscleBiomechanics(base);
    const second=stepHumanMuscleBiomechanics({...base,segments:first.next_segments,previous_muscle_kinematics:first.next_muscle_kinematics,previous_fiber_lengths:first.next_fiber_lengths,activation_states:first.next_activation_states,joint_runtime:[{...base.joint_runtime[0],state:first.joint_steps[0].dynamics.next_state}]});
    expect(second.kinematics.muscles[0].musculotendon_length_rate_m_s).not.toBeNull();
    expect(second.next_segments.find(item=>item.segment_id==="forearm")!.joint_angle_radians).toBeGreaterThan(first.next_segments.find(item=>item.segment_id==="forearm")!.joint_angle_radians!);
  });

  it("rejects incomplete state sets and ambiguous joint-angle bindings",()=>{
    expect(()=>stepHumanMuscleBiomechanics({...base,previous_fiber_lengths:[]})).toThrow(/完全一致/);
    expect(()=>stepHumanMuscleBiomechanics({...base,joint_angle_bindings:[{joint_id:"elbow",segment_id:"forearm"},{joint_id:"elbow",segment_id:"forearm"}]})).toThrow(/完全一致且唯一/);
  });
  it("maps foot-ground reaction force into ancestor joint torque and carries contact points forward",()=>{
    const result=stepHumanMuscleBiomechanics({...base,ground_contact:{parameters:{ground_point_world_m:{x:0,y:0,z:0},ground_normal_world:{x:0,y:1,z:0},normal_stiffness_newtons_per_meter:10000,normal_damping_newton_seconds_per_meter:50,friction_coefficient:0.6,tangential_damping_newton_seconds_per_meter:100},points:[{contact_id:"foot-pad",segment_id:"forearm",local_point_m:{x:0.3,y:-0.1,z:0}}]}});
    expect(result.ground_contact?.contacts[0].contact_active).toBe(true);
    expect(result.ground_contact?.contacts[0].normal_force_newtons).toBeGreaterThan(0);
    expect(result.contact_torques_by_joint[0].joint_id).toBe("elbow");
    expect(result.contact_torques_by_joint[0].torque_newton_meters).toBeGreaterThan(0);
    expect(result.joint_steps[0].dynamics.applied_torque_newton_meters).toBeGreaterThan(result.muscle_system.joint_torques[0].net_torque_newton_meters);
    expect(result.next_ground_contact_points?.[0].point_world_m.y).toBeLessThan(0);
  });


  it("surfaces sliding ground contacts through the unified biomechanics runtime",()=>{
    const pose=stepHumanMuscleBiomechanics(base);
    const frame=pose.kinematics.segment_frames.find(item=>item.segment_id==="forearm")!;
    const currentPoint=transformBodyLocalPointToWorld({x:0.3,y:-0.1,z:0},frame.position,frame.orientation);
    const result=stepHumanMuscleBiomechanics({...base,ground_contact:{
      parameters:{ground_point_world_m:{x:0,y:0,z:0},ground_normal_world:{x:0,y:1,z:0},
        normal_stiffness_newtons_per_meter:10000,normal_damping_newton_seconds_per_meter:0,
        friction_coefficient:0.6,tangential_damping_newton_seconds_per_meter:100},
      points:[{contact_id:"sliding-foot-pad",segment_id:"forearm",local_point_m:{x:0.3,y:-0.1,z:0},
        previous_point_world_m:{x:currentPoint.x-0.1,y:currentPoint.y,z:currentPoint.z}}]
    }});
    expect(result.ground_contact?.contacts[0].contact_active).toBe(true);
    expect(result.ground_contact?.contacts[0].sliding).toBe(true);
    expect(result.sliding_contact_ids).toEqual(["sliding-foot-pad"]);
  });

  it("rejects contact points attached to unknown skeleton segments",()=>{
    expect(()=>stepHumanMuscleBiomechanics({...base,ground_contact:{parameters:{ground_point_world_m:{x:0,y:0,z:0},ground_normal_world:{x:0,y:1,z:0},normal_stiffness_newtons_per_meter:1000,normal_damping_newton_seconds_per_meter:10,friction_coefficient:0.5,tangential_damping_newton_seconds_per_meter:10},points:[{contact_id:"bad",segment_id:"missing-foot",local_point_m:{x:0,y:0,z:0}}]}})).toThrow(/未知骨骼段/);
  });
  it("computes whole-body COM support margin from active foot contacts",()=>{
    const result=stepHumanMuscleBiomechanics({...base,body_mass_properties:[{segment_id:"torso",mass_kg:60,center_of_mass_local_m:{x:0,y:1,z:0}}],body_com_velocity_world_mps:{x:0,y:0,z:0},
      ground_contact:{parameters:{ground_point_world_m:{x:0,y:0,z:0},ground_normal_world:{x:0,y:1,z:0},normal_stiffness_newtons_per_meter:10000,normal_damping_newton_seconds_per_meter:50,friction_coefficient:0.6,tangential_damping_newton_seconds_per_meter:100},
        points:[{contact_id:"heel-left",segment_id:"forearm",local_point_m:{x:-0.081855,y:-0.2,z:-0.2}},{contact_id:"toe-left",segment_id:"forearm",local_point_m:{x:-0.081855,y:-0.2,z:0.2}},{contact_id:"toe-right",segment_id:"forearm",local_point_m:{x:-0.041855,y:-0.2,z:0.2}},{contact_id:"heel-right",segment_id:"forearm",local_point_m:{x:-0.041855,y:-0.2,z:-0.2}}]}});
    expect(result.posture_stability?.total_mass_kg).toBe(60);
    expect(result.posture_stability?.stability).toBe("inside_support_polygon");
    expect(result.posture_stability?.stability_margin_m).toBeGreaterThan(0);
    expect(result.posture_stability?.support_polygon_world_m.every(point=>Math.abs(point.y)<1e-10)).toBe(true);
    expect(result.posture_stability?.dynamic_balance?.stability).toBe("inside_capture_region");
  });

  it("creates a bounded recovery step only when the dynamic capture point is outside support",()=>{
    const result=stepHumanMuscleBiomechanics({...base,body_mass_properties:[{segment_id:"torso",mass_kg:60,center_of_mass_local_m:{x:0,y:1,z:0}}],
      body_com_velocity_world_mps:{x:3,y:0,z:0},
      recovery_step_planning:{support_side:"left",left_foot_world_m:{x:-0.2,y:0,z:0},right_foot_world_m:{x:0.2,y:0,z:0},max_step_distance_m:0.5},
      recovery_step_trajectory:{duration_seconds:0.8,lift_height_m:0.1,sample_count:9,obstacles:[{obstacle_id:"crate",min_world_m:{x:0.4,y:0.08,z:-0.1},max_world_m:{x:0.5,y:0.16,z:0.1}}]},
      ground_contact:{parameters:{ground_point_world_m:{x:0,y:0,z:0},ground_normal_world:{x:0,y:1,z:0},normal_stiffness_newtons_per_meter:10000,normal_damping_newton_seconds_per_meter:50,friction_coefficient:0.6,tangential_damping_newton_seconds_per_meter:100},
        points:[{contact_id:"heel-left",segment_id:"forearm",local_point_m:{x:-0.081855,y:-0.2,z:-0.2}},{contact_id:"toe-left",segment_id:"forearm",local_point_m:{x:-0.081855,y:-0.2,z:0.2}},{contact_id:"toe-right",segment_id:"forearm",local_point_m:{x:-0.041855,y:-0.2,z:0.2}},{contact_id:"heel-right",segment_id:"forearm",local_point_m:{x:-0.041855,y:-0.2,z:-0.2}}]}});
    expect(result.posture_stability?.dynamic_balance?.stability).toBe("outside_capture_region");
    expect(result.recovery_step_plan?.status).toBe("bounded_step");
    expect(result.recovery_step_plan?.swing_side).toBe("right");
    expect(result.recovery_step_plan?.planned_distance_m).toBeCloseTo(0.5,8);
    expect(result.recovery_step_plan?.execution).toBe("not_executed");
    expect(result.recovery_step_trajectory?.status).toBe("trajectory_generated");
    expect(result.recovery_step_trajectory?.points).toHaveLength(9);
    expect(result.recovery_step_trajectory?.points[4].position_world_m.y).toBeCloseTo(0.1,8);
    expect(result.recovery_step_trajectory?.execution).toBe("not_executed");
    expect(result.recovery_step_trajectory?.collision_check.status).toBe("sampled_collision");
  });

});