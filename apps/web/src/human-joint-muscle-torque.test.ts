import { describe, expect, it } from "vitest";
import { evaluateReviewedJointMuscleTorque as evaluateTorque, type JointMusclePoseCondition, type ReviewedMuscleMomentArm } from "./human-joint-muscle-torque";
import type { HillMuscleForceResult } from "./human-muscle-force-model";
import type { HumanMuscleStructuralTopology } from "./human-muscle-topology";
import type { HumanAnatomyGraph } from "./human-anatomy-graph";

function force(tendon_force_newtons: number): HillMuscleForceResult {
  return { active_force_newtons: tendon_force_newtons, passive_force_newtons: 0, fiber_force_newtons: tendon_force_newtons,
    tendon_force_newtons, active_length_factor: 1, force_velocity_factor: 1, pennation_projection: 1,
    model_status: "sandbox_estimate", assumptions: ["test fixture"] };
}
function topology(muscle_id: string, joint = "joint-a", status: "structurally_connected" | "incomplete" = "structurally_connected"): HumanMuscleStructuralTopology {
  return { muscle_id, muscle_label: muscle_id, origin_bone_ids: ["bone-a"], insertion_bone_ids: status === "incomplete" ? [] : ["bone-b"],
    spanned_joint_ids: status === "incomplete" ? [] : [joint], topology_status: status,
    evidence_relationship_ids: status === "incomplete" ? [muscle_id + "-origin"] : [muscle_id + "-origin", muscle_id + "-insert", muscle_id + "-span"] };
}
function arm(muscle_id: string, signed_moment_arm_m: number, overrides: Partial<ReviewedMuscleMomentArm> = {}): ReviewedMuscleMomentArm {
  return { muscle_id, joint_id: "joint-a", signed_moment_arm_m, review_status: "reviewed",
    source_url: "https://example.org/moment-arm", source_title: "示例力臂来源", source_license: "示例许可待核验",
    source_evidence: "测试占位，不代表真实人体测量", reviewer: "reviewer-1", measurement_method: "fixture protocol", population: "test-only fixture",
    measurement_condition: { joint_angle_radians: 0.25, musculotendon_length_m: 0.3, joint_angle_tolerance_radians: 0.05, musculotendon_length_tolerance_m: 0.02 }, ...overrides };
}

function anatomyGraph(items: HumanMuscleStructuralTopology[]): HumanAnatomyGraph {
  const source = { url: "https://example.org/test", title: "测试占位来源", license: "测试许可占位", version: "fixture-v1", evidence: "仅用于自动化测试，不代表真实解剖事实" };
  const nodes: HumanAnatomyGraph["nodes"] = [];
  const relationships: HumanAnatomyGraph["relationships"] = [];
  const addNode = (id: string, structure_type: "muscle" | "bone" | "joint") => {
    if (!nodes.some((node) => node.id === id)) nodes.push({ id, label: id, structure_type, ontology: "fixture", ontology_version: "1", laterality: "unspecified", review_status: "reviewed", reviewer: "test-only", source });
  };
  for (const item of items) {
    addNode(item.muscle_id, "muscle");
    item.origin_bone_ids.forEach((id) => { addNode(id, "bone"); relationships.push({ id: item.muscle_id + "-origin", from_node: item.muscle_id, relationship: "originates_at", to_node: id, review_status: "reviewed", reviewer: "test-only", source }); });
    item.insertion_bone_ids.forEach((id) => { addNode(id, "bone"); relationships.push({ id: item.muscle_id + "-insert", from_node: item.muscle_id, relationship: "inserts_at", to_node: id, review_status: "reviewed", reviewer: "test-only", source }); });
    item.spanned_joint_ids.forEach((id) => { addNode(id, "joint"); relationships.push({ id: item.muscle_id + "-span", from_node: item.muscle_id, relationship: "spans", to_node: id, review_status: "reviewed", reviewer: "test-only", source }); });
  }
  return { schema_version: 1, nodes, relationships };
}

const defaultPose: JointMusclePoseCondition = { joint_angle_radians: 0.25, musculotendon_length_by_muscle_m: { "agonist": 0.3, "antagonist": 0.3, "muscle-a": 0.3 } };
function evaluateReviewedJointMuscleTorque(jointId: string, topologyItems: HumanMuscleStructuralTopology[], forceItems: Array<{ muscle_id: string; force: HillMuscleForceResult }>, arms: ReviewedMuscleMomentArm[], graph: HumanAnatomyGraph, pose: JointMusclePoseCondition = defaultPose) {
  return evaluateTorque(jointId, topologyItems, forceItems, arms, graph, pose);
}

describe("reviewed joint muscle torque sandbox model", () => {
  it("sums signed muscle torques and separates positive and negative contributions", () => {
    const result = evaluateReviewedJointMuscleTorque("joint-a", [topology("agonist"), topology("antagonist")],
      [{ muscle_id: "agonist", force: force(100) }, { muscle_id: "antagonist", force: force(60) }],
      [arm("agonist", 0.04), arm("antagonist", -0.03)], anatomyGraph([topology("agonist"), topology("antagonist")]));
    expect(result.net_torque_newton_meters).toBeCloseTo(2.2, 10);
    expect(result.positive_torque_newton_meters).toBeCloseTo(4, 10);
    expect(result.negative_torque_newton_meters).toBeCloseTo(-1.8, 10);
    expect(result.contributions.map((item) => item.muscle_id)).toEqual(["agonist", "antagonist"]);
    expect(result.model_status).toBe("sandbox_estimate");
  });

  it("requires a reviewed moment arm and provenance for every force input", () => {
    expect(() => evaluateReviewedJointMuscleTorque("joint-a", [topology("muscle-a")],
      [{ muscle_id: "muscle-a", force: force(100) }], [], anatomyGraph([topology("muscle-a")]))).toThrow(/缺少已审核肌肉力臂/);
    expect(() => evaluateReviewedJointMuscleTorque("joint-a", [topology("muscle-a")],
      [{ muscle_id: "muscle-a", force: force(100) }], [arm("muscle-a", 0.03, { reviewer: "" })], anatomyGraph([topology("muscle-a")]))).toThrow(/来源证据/);
  });

  it("rejects muscles without reviewed complete topology across the target joint", () => {
    expect(() => evaluateReviewedJointMuscleTorque("joint-a", [topology("muscle-a", "joint-a", "incomplete")],
      [{ muscle_id: "muscle-a", force: force(100) }], [arm("muscle-a", 0.03)], anatomyGraph([topology("muscle-a", "joint-a", "incomplete")]))).toThrow(/拓扑未确认/);
    expect(() => evaluateReviewedJointMuscleTorque("joint-b", [topology("muscle-a")],
      [{ muscle_id: "muscle-a", force: force(100) }], [arm("muscle-a", 0.03, { joint_id: "joint-b" })], anatomyGraph([topology("muscle-a")]))).toThrow(/拓扑未确认/);
  });

  it("requires complete, unique anatomy evidence on structurally connected topology", () => {
    const missingEvidence = { ...topology("muscle-a"), evidence_relationship_ids: [] };
    expect(() => evaluateReviewedJointMuscleTorque("joint-a", [missingEvidence],
      [{ muscle_id: "muscle-a", force: force(100) }], [arm("muscle-a", 0.03)], anatomyGraph([topology("muscle-a")]))).toThrow(/缺少起点、止点、跨关节或解剖证据/);
    const duplicateOrigins = { ...topology("muscle-a"), origin_bone_ids: ["bone-a", "bone-a"] };
    expect(() => evaluateReviewedJointMuscleTorque("joint-a", [duplicateOrigins],
      [{ muscle_id: "muscle-a", force: force(100) }], [arm("muscle-a", 0.03)], anatomyGraph([topology("muscle-a")]))).toThrow(/起点骨骼列表/);
  });


  it("rejects a topology that invents or misattributes graph relationship evidence", () => {
    const forged = { ...topology("muscle-a"), evidence_relationship_ids: ["invented-origin", "muscle-a-insert", "muscle-a-span"] };
    expect(() => evaluateReviewedJointMuscleTorque("joint-a", [forged],
      [{ muscle_id: "muscle-a", force: force(100) }], [arm("muscle-a", 0.03)], anatomyGraph([topology("muscle-a")]))).toThrow(/与已审核解剖关系图不一致/);
  });

  it("bounds batch sizes before processing muscle topology and force inputs", () => {
    const oversized = Array.from({ length: 513 }, (_, index) => topology(`muscle-${index}`));
    expect(() => evaluateReviewedJointMuscleTorque("joint-a", oversized, [], [], anatomyGraph(oversized))).toThrow(/不得超过 512 项/);
  });

  it("rejects duplicate topology entries instead of silently overwriting them", () => {
    expect(() => evaluateReviewedJointMuscleTorque("joint-a", [topology("muscle-a"), topology("muscle-a")],
      [{ muscle_id: "muscle-a", force: force(100) }], [arm("muscle-a", 0.03)], anatomyGraph([topology("muscle-a")]))).toThrow(/拓扑标识为空或重复/);
  });

  it("rejects moment arms outside their reviewed joint-angle and muscle-length measurement condition", () => {
    const arms = [arm("muscle-a", 0.03)];
    const inputs = [topology("muscle-a")];
    const forces = [{ muscle_id: "muscle-a", force: force(100) }];
    const graph = anatomyGraph(inputs);
    expect(() => evaluateReviewedJointMuscleTorque("joint-a", inputs, forces, arms, graph,
      { joint_angle_radians: 0.5, musculotendon_length_by_muscle_m: { "muscle-a": 0.3 } })).toThrow(/超出已审核.*测量条件/);
    expect(() => evaluateReviewedJointMuscleTorque("joint-a", inputs, forces, arms, graph,
      { joint_angle_radians: 0.25, musculotendon_length_by_muscle_m: { "muscle-a": 0.5 } })).toThrow(/超出已审核.*测量条件/);
    expect(() => evaluateReviewedJointMuscleTorque("joint-a", inputs, forces, arms, graph,
      { joint_angle_radians: 0.25, musculotendon_length_by_muscle_m: {} })).toThrow(/超出已审核.*测量条件/);
  });

  it("requires an HTTP(S) provenance URL for reviewed moment arms", () => {
    expect(() => evaluateReviewedJointMuscleTorque("joint-a", [topology("muscle-a")],
      [{ muscle_id: "muscle-a", force: force(100) }], [arm("muscle-a", 0.03, { source_url: "javascript:alert(1)" })], anatomyGraph([topology("muscle-a")])))
      .toThrow(/必须使用 HTTP/);
    expect(() => evaluateReviewedJointMuscleTorque("joint-a", [topology("muscle-a")],
      [{ muscle_id: "muscle-a", force: force(100) }], [arm("muscle-a", 0.03, { source_url: "not-a-url" })], anatomyGraph([topology("muscle-a")])))
      .toThrow(/地址无效/);
  });

  it("rejects duplicate inputs, missing forces, and implausible moment arm values", () => {
    expect(() => evaluateReviewedJointMuscleTorque("joint-a", [topology("muscle-a")],
      [{ muscle_id: "muscle-a", force: force(100) }, { muscle_id: "muscle-a", force: force(100) }],
      [arm("muscle-a", 0.03)], anatomyGraph([topology("muscle-a")]))).toThrow(/重复/);
    expect(() => evaluateReviewedJointMuscleTorque("joint-a", [topology("muscle-a")], [],
      [arm("muscle-a", 0.03)], anatomyGraph([topology("muscle-a")]))).toThrow(/缺少肌肉力计算结果/);
    expect(() => evaluateReviewedJointMuscleTorque("joint-a", [topology("muscle-a")],
      [{ muscle_id: "muscle-a", force: force(100) }], [arm("muscle-a", 0.8)], anatomyGraph([topology("muscle-a")]))).toThrow(/有符号肌肉力臂/);
  });
});