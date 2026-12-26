import { describe, expect, it } from "vitest";
import { stepHumanMuscleSystem, type MuscleSystemModel } from "./human-muscle-system-step";
import type { MuscleCoordinationResult } from "./human-muscle-coordination";
import type { MuscleActivationRuntimeState } from "./human-muscle-control-step";
import type { HumanMuscleStructuralTopology } from "./human-muscle-topology";
import type { HumanAnatomyGraph } from "./human-anatomy-graph";
import type { ReviewedMuscleMomentArm } from "./human-joint-muscle-torque";

const parameters={maximum_isometric_force_newtons:1000,optimal_fiber_length_m:0.1,active_length_width:0.5,passive_slack_length_ratio:1.05,passive_stiffness:3,maximum_eccentric_force_ratio:1.4,eccentric_saturation_velocity_ratio:1,concentric_hill_shape:0.25,pennation_angle_radians:0,tendon_force_transmission:1};
const coordination:MuscleCoordinationResult={excitation_targets:[{muscle_id:"agonist",excitation:1,estimated_torque_by_joint:[{joint_id:"elbow",torque_newton_meters:40}]},{muscle_id:"antagonist",excitation:1,estimated_torque_by_joint:[{joint_id:"elbow",torque_newton_meters:-30}]}],joint_residuals:[],objective_value:0,iterations:10,model_status:"sandbox_estimate",assumptions:["fixture"]};
const activationStates:MuscleActivationRuntimeState[]=["agonist","antagonist"].map(muscle_id=>({muscle_id,activation:0,parameters:{activation_time_constant_seconds:0.04,deactivation_time_constant_seconds:0.06}}));
const muscleModels:MuscleSystemModel[]=["agonist","antagonist"].map(muscle_id=>({muscle_id,parameters,state:{normalized_fiber_length:1,normalized_shortening_velocity:0}}));
const topology:HumanMuscleStructuralTopology[]=["agonist","antagonist"].map(muscle_id=>({muscle_id,muscle_label:muscle_id,origin_bone_ids:["humerus"],insertion_bone_ids:["radius"],spanned_joint_ids:["elbow"],topology_status:"structurally_connected",evidence_relationship_ids:[muscle_id+"-origin",muscle_id+"-insert",muscle_id+"-span"]}));
const anatomy_graph:HumanAnatomyGraph={schema_version:1,nodes:[{id:"agonist",label:"agonist",structure_type:"muscle",ontology:"fixture",ontology_version:"1",laterality:"unspecified",review_status:"reviewed",reviewer:"test-only",source:{url:"https://example.org/test",title:"测试占位",license:"测试许可",version:"fixture",evidence:"仅用于测试，不代表真实解剖事实"}},{id:"antagonist",label:"antagonist",structure_type:"muscle",ontology:"fixture",ontology_version:"1",laterality:"unspecified",review_status:"reviewed",reviewer:"test-only",source:{url:"https://example.org/test",title:"测试占位",license:"测试许可",version:"fixture",evidence:"仅用于测试，不代表真实解剖事实"}},{id:"humerus",label:"humerus",structure_type:"bone",ontology:"fixture",ontology_version:"1",laterality:"unspecified",review_status:"reviewed",reviewer:"test-only",source:{url:"https://example.org/test",title:"测试占位",license:"测试许可",version:"fixture",evidence:"仅用于测试，不代表真实解剖事实"}},{id:"radius",label:"radius",structure_type:"bone",ontology:"fixture",ontology_version:"1",laterality:"unspecified",review_status:"reviewed",reviewer:"test-only",source:{url:"https://example.org/test",title:"测试占位",license:"测试许可",version:"fixture",evidence:"仅用于测试，不代表真实解剖事实"}},{id:"elbow",label:"elbow",structure_type:"joint",ontology:"fixture",ontology_version:"1",laterality:"unspecified",review_status:"reviewed",reviewer:"test-only",source:{url:"https://example.org/test",title:"测试占位",license:"测试许可",version:"fixture",evidence:"仅用于测试，不代表真实解剖事实"}}],relationships:[{id:"agonist-origin",from_node:"agonist",relationship:"originates_at",to_node:"humerus",review_status:"reviewed",reviewer:"test-only",source:{url:"https://example.org/test",title:"测试占位",license:"测试许可",version:"fixture",evidence:"仅用于测试，不代表真实解剖事实"}},{id:"agonist-insert",from_node:"agonist",relationship:"inserts_at",to_node:"radius",review_status:"reviewed",reviewer:"test-only",source:{url:"https://example.org/test",title:"测试占位",license:"测试许可",version:"fixture",evidence:"仅用于测试，不代表真实解剖事实"}},{id:"agonist-span",from_node:"agonist",relationship:"spans",to_node:"elbow",review_status:"reviewed",reviewer:"test-only",source:{url:"https://example.org/test",title:"测试占位",license:"测试许可",version:"fixture",evidence:"仅用于测试，不代表真实解剖事实"}},{id:"antagonist-origin",from_node:"antagonist",relationship:"originates_at",to_node:"humerus",review_status:"reviewed",reviewer:"test-only",source:{url:"https://example.org/test",title:"测试占位",license:"测试许可",version:"fixture",evidence:"仅用于测试，不代表真实解剖事实"}},{id:"antagonist-insert",from_node:"antagonist",relationship:"inserts_at",to_node:"radius",review_status:"reviewed",reviewer:"test-only",source:{url:"https://example.org/test",title:"测试占位",license:"测试许可",version:"fixture",evidence:"仅用于测试，不代表真实解剖事实"}},{id:"antagonist-span",from_node:"antagonist",relationship:"spans",to_node:"elbow",review_status:"reviewed",reviewer:"test-only",source:{url:"https://example.org/test",title:"测试占位",license:"测试许可",version:"fixture",evidence:"仅用于测试，不代表真实解剖事实"}}]};

function arm(muscle_id:string,signed_moment_arm_m:number):ReviewedMuscleMomentArm{return {muscle_id,joint_id:"elbow",signed_moment_arm_m,review_status:"reviewed",source_url:"https://example.org/moment-arm",source_title:"测试示例",source_license:"测试占位许可",source_evidence:"虚构测试证据，不代表真实人体测量",reviewer:"test-reviewer"};}

describe("integrated sandbox muscle system step",()=>{
  it("connects excitation, activation dynamics, Hill force, and signed joint torque",()=>{
    const result=stepHumanMuscleSystem({coordination,activation_states:activationStates,muscle_models:muscleModels,topology,anatomy_graph,reviewed_moment_arms:[arm("agonist",0.04),arm("antagonist",-0.03)],joint_ids:["elbow"],elapsed_seconds:0.04});
    const expectedActivation=1-Math.exp(-1);
    expect(result.activation_steps.every(step=>Math.abs(step.next_activation-expectedActivation)<1e-12)).toBe(true);
    expect(result.muscle_forces.every(item=>item.force.tendon_force_newtons>0)).toBe(true);
    expect(result.joint_torques[0].net_torque_newton_meters).toBeCloseTo(expectedActivation*10,8);
    expect(result.joint_torques[0].positive_torque_newton_meters).toBeCloseTo(expectedActivation*40,8);
    expect(result.joint_torques[0].negative_torque_newton_meters).toBeCloseTo(-expectedActivation*30,8);
  });

  it("rejects mismatched muscle models and missing reviewed moment-arm evidence",()=>{
    expect(()=>stepHumanMuscleSystem({coordination,activation_states:activationStates,muscle_models:muscleModels.slice(0,1),topology,anatomy_graph,reviewed_moment_arms:[arm("agonist",0.04),arm("antagonist",-0.03)],joint_ids:["elbow"],elapsed_seconds:0.01})).toThrow(/完全一致/);
    expect(()=>stepHumanMuscleSystem({coordination,activation_states:activationStates,muscle_models:muscleModels,topology,anatomy_graph,reviewed_moment_arms:[arm("agonist",0.04)],joint_ids:["elbow"],elapsed_seconds:0.01})).toThrow(/缺少已审核肌肉力臂/);
  });

  it("rejects unconnected muscles as torque contributors",()=>{
    const incomplete=topology.map(item=>({...item,topology_status:"incomplete" as const}));
    expect(()=>stepHumanMuscleSystem({coordination,activation_states:activationStates,muscle_models:muscleModels,topology:incomplete,anatomy_graph,reviewed_moment_arms:[arm("agonist",0.04),arm("antagonist",-0.03)],joint_ids:["elbow"],elapsed_seconds:0.01})).toThrow(/没有已审核且结构连通的肌肉/);
  });
  it("solves tendon-fiber equilibrium and feeds solved fiber state into Hill force",()=>{
    const geometry=["agonist","antagonist"].map(muscle_id=>({muscle_id,musculotendon_length_m:0.31,previous_fiber_length_m:0.1,tendon_slack_length_m:0.2,tendon_strain_at_max_isometric_force:0.05,tendon_curve_shape:3}));
    const result=stepHumanMuscleSystem({coordination,activation_states:activationStates,muscle_models:muscleModels,topology,anatomy_graph,reviewed_moment_arms:[arm("agonist",0.04),arm("antagonist",-0.03)],joint_ids:["elbow"],elapsed_seconds:0.04,series_elastic_geometry:geometry});
    expect(result.series_elastic_solutions).toHaveLength(2);
    expect(result.series_elastic_solutions.every(item=>Math.abs(item.equilibrium_residual_newtons)<0.01)).toBe(true);
    expect(result.muscle_forces[0].force.fiber_force_newtons).toBeGreaterThan(0);
    expect(result.muscle_forces[0].force.tendon_force_newtons).toBeCloseTo(result.series_elastic_solutions[0].tendon_force_newtons,3);
    expect(result.joint_torques[0].net_torque_newton_meters).toBeCloseTo(result.joint_torques[0].positive_torque_newton_meters+result.joint_torques[0].negative_torque_newton_meters,10);
    expect(()=>stepHumanMuscleSystem({coordination,activation_states:activationStates,muscle_models:muscleModels,topology,anatomy_graph,reviewed_moment_arms:[arm("agonist",0.04),arm("antagonist",-0.03)],joint_ids:["elbow"],elapsed_seconds:0.04,series_elastic_geometry:geometry.slice(0,1)})).toThrow(/完整几何输入/);
  });
});