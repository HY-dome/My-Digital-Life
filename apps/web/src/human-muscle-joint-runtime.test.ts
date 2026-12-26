import { describe, expect, it } from "vitest";
import { stepMuscleDrivenJointRuntime } from "./human-muscle-joint-runtime";
import type { MuscleCoordinationResult } from "./human-muscle-coordination";
import type { MuscleActivationRuntimeState } from "./human-muscle-control-step";
import type { MuscleSystemModel } from "./human-muscle-system-step";
import type { HumanMuscleStructuralTopology } from "./human-muscle-topology";
import type { ReviewedMuscleMomentArm } from "./human-joint-muscle-torque";

const parameters={maximum_isometric_force_newtons:1000,optimal_fiber_length_m:0.1,active_length_width:0.5,passive_slack_length_ratio:1.05,passive_stiffness:3,maximum_eccentric_force_ratio:1.4,eccentric_saturation_velocity_ratio:1,concentric_hill_shape:0.25,pennation_angle_radians:0,tendon_force_transmission:1};
const coordination:MuscleCoordinationResult={excitation_targets:[{muscle_id:"agonist",excitation:1,estimated_torque_by_joint:[{joint_id:"elbow",torque_newton_meters:40}]},{muscle_id:"antagonist",excitation:1,estimated_torque_by_joint:[{joint_id:"elbow",torque_newton_meters:-30}]}],joint_residuals:[],objective_value:0,iterations:10,model_status:"sandbox_estimate",assumptions:["fixture"]};
const activation_states:MuscleActivationRuntimeState[]=["agonist","antagonist"].map(muscle_id=>({muscle_id,activation:0,parameters:{activation_time_constant_seconds:0.04,deactivation_time_constant_seconds:0.06}}));
const muscle_models:MuscleSystemModel[]=["agonist","antagonist"].map(muscle_id=>({muscle_id,parameters,state:{normalized_fiber_length:1,normalized_shortening_velocity:0}}));
const topology:HumanMuscleStructuralTopology[]=["agonist","antagonist"].map(muscle_id=>({muscle_id,muscle_label:muscle_id,origin_bone_ids:["humerus"],insertion_bone_ids:["radius"],spanned_joint_ids:["elbow"],topology_status:"structurally_connected",evidence_relationship_ids:[`${muscle_id}-edge`]}));
function arm(muscle_id:string,signed_moment_arm_m:number):ReviewedMuscleMomentArm{return {muscle_id,joint_id:"elbow",signed_moment_arm_m,review_status:"reviewed",source_url:"https://example.org/moment-arm",source_title:"测试示例",source_license:"测试占位许可",source_evidence:"虚构测试证据，不代表真实人体测量",reviewer:"test-reviewer"};}
const runtime={joint_id:"elbow",parameters:{moment_of_inertia_kg_m2:1,rotational_damping_newton_meter_seconds_per_radian:0,minimum_angle_radians:-1,maximum_angle_radians:1},state:{angle_radians:0,angular_velocity_radians_per_second:0}};
const base={coordination,activation_states,muscle_models,topology,reviewed_moment_arms:[arm("agonist",0.04),arm("antagonist",-0.03)],joint_ids:["elbow"],elapsed_seconds:0.04,joint_runtime:[runtime]};

describe("muscle-driven joint runtime",()=>{
  it("feeds the synthesized muscle torque into joint angular integration",()=>{
    const result=stepMuscleDrivenJointRuntime(base);
    const activation=1-Math.exp(-1);
    const torque=activation*10;
    expect(result.joint_steps[0].muscle_torque_newton_meters).toBeCloseTo(torque,10);
    expect(result.joint_steps[0].dynamics.net_torque_newton_meters).toBeCloseTo(torque,10);
    expect(result.joint_steps[0].dynamics.angular_acceleration_radians_per_second_squared).toBeCloseTo(torque,10);
    expect(result.joint_steps[0].dynamics.next_state.angular_velocity_radians_per_second).toBeCloseTo(torque*0.04,10);
    expect(result.joint_steps[0].dynamics.next_state.angle_radians).toBeCloseTo(torque*0.04*0.04,10);
  });

  it("includes external and gravity loads and respects joint limits",()=>{
    const result=stepMuscleDrivenJointRuntime({...base,joint_runtime:[{...runtime,external_torque_newton_meters:2,gravity_torque_newton_meters:-1,parameters:{...runtime.parameters,maximum_angle_radians:0.005}}]});
    expect(result.joint_steps[0].dynamics.applied_torque_newton_meters).toBeCloseTo((1-Math.exp(-1))*10+1,10);
    expect(result.joint_steps[0].dynamics.next_state.angle_radians).toBe(0.005);
    expect(result.joint_steps[0].dynamics.constraint_applied).toBe("maximum_angle");
    expect(result.joint_steps[0].dynamics.next_state.angular_velocity_radians_per_second).toBe(0);
  });

  it("rejects missing or duplicate joint runtime records",()=>{
    expect(()=>stepMuscleDrivenJointRuntime({...base,joint_runtime:[]})).toThrow(/完全一致/);
    expect(()=>stepMuscleDrivenJointRuntime({...base,joint_runtime:[runtime,runtime]})).toThrow(/不能为空或重复/);
  });
});