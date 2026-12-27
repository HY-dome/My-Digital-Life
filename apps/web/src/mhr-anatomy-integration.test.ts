import { describe, expect, it } from "vitest";
import { validateMhrRigMetadata } from "./mhr-rig-metadata";
import { validateMhrAnatomyMappingSet } from "./mhr-anatomy-mapping";
import { validateHumanAnatomyGraph } from "./human-anatomy-graph";
import { buildReviewedMhrAnatomyIntegration, getReviewedAnatomyNeighborhood } from "./mhr-anatomy-integration";

const source = { url: "https://example.org/anatomy", title: "示例来源", license: "示例许可，待核验", version: "example-v1", evidence: "测试占位，不代表真实人体事实" };
function rig() {
  const parents = Array.from({ length: 127 }, (_, index) => index === 0 ? -1 : index - 1);
  return validateMhrRigMetadata({ rig_skeleton_available: true, rig_joint_count: 127, rig_joints: parents.map((parent, index) => ({
    index, name: `joint_${index}`, parent_index: parent, parent_name: parent >= 0 ? `joint_${parent}` : null,
    child_indices: index < 126 ? [index + 1] : [], child_count: index < 126 ? 1 : 0, is_leaf: index === 126,
    depth: index, subtree_joint_count: 127 - index
  })) });
}
function mapping(overrides: Record<string, unknown> = {}) {
  return validateMhrAnatomyMappingSet({ schema_version: 1, rig_joint_count: 127, mappings: [{
    rig_joint_name: "joint_12", anatomy_id: "FMA:example-joint", anatomy_label: "示例关节", structure_type: "joint",
    ontology: "example-ontology", ontology_version: "example-v1", source_url: source.url, source_title: source.title,
    source_license: source.license, source_evidence: source.evidence, mapping_method: "manual_expert",
    review_status: "reviewed", laterality: "left", confidence: 0.95, reviewer: "reviewer-1", ...overrides
  }] }, rig());
}
function graph(overrides: Record<string, unknown> = {}) {
  return validateHumanAnatomyGraph({ schema_version: 1, nodes: [{
    id: "FMA:example-joint", label: "示例关节", structure_type: "joint", ontology: "example-ontology",
    ontology_version: "example-v1", laterality: "left", review_status: "reviewed", reviewer: "reviewer-2",
    source, ...overrides
  }], relationships: [] });
}

describe("MHR rig and reviewed anatomy integration", () => {
  it("joins only explicit reviewed mappings to matching reviewed anatomy nodes", () => {
    const result = buildReviewedMhrAnatomyIntegration(rig(), mapping(), graph());
    expect(result.links).toHaveLength(1);
    expect(result.links[0]).toMatchObject({ rig_joint_index: 12, rig_joint_name: "joint_12",
      anatomy_node_id: "FMA:example-joint", anatomy_label: "示例关节", laterality: "left",
      mapping_confidence: 0.95, mapping_reviewer: "reviewer-1" });
  });

  it("does not promote candidate mappings into the rig anatomy links", () => {
    const result = buildReviewedMhrAnatomyIntegration(rig(), mapping({
      review_status: "candidate", mapping_method: "algorithmic_candidate", reviewer: null
    }), graph());
    expect(result.links).toHaveLength(0);
  });

  it("rejects missing nodes, unreviewed nodes and mismatched terminology", () => {
    expect(() => buildReviewedMhrAnatomyIntegration(rig(), mapping(),
      validateHumanAnatomyGraph({ schema_version: 1, nodes: [], relationships: [] }))).toThrow(/缺少人体结构节点/);
    expect(() => buildReviewedMhrAnatomyIntegration(rig(), mapping(), graph({ review_status: "candidate", reviewer: null }))).toThrow(/未审核结构节点/);
    expect(() => buildReviewedMhrAnatomyIntegration(rig(), mapping(), graph({ label: "不同标签" }))).toThrow(/术语、类别或侧别不一致/);
    expect(() => buildReviewedMhrAnatomyIntegration(rig(), mapping(), graph({ laterality: "right" }))).toThrow(/术语、类别或侧别不一致/);
  });

  it("rejects mappings that refer to unknown rig joints", () => {
    const invalid = mapping();
    invalid.mappings[0].rig_joint_name = "missing_joint";
    expect(() => buildReviewedMhrAnatomyIntegration(rig(), invalid, graph())).toThrow(/未知 MHR 关节/);
  });

  it("returns only reviewed neighboring relationships for a reviewed node", () => {
    const anatomy = validateHumanAnatomyGraph({ schema_version: 1, nodes: [
      { id: "joint-a", label: "关节 A", structure_type: "joint", ontology: "example", ontology_version: "1", laterality: "left", review_status: "reviewed", reviewer: "r1", source },
      { id: "bone-a", label: "骨骼 A", structure_type: "bone", ontology: "example", ontology_version: "1", laterality: "left", review_status: "reviewed", reviewer: "r1", source },
      { id: "bone-b", label: "骨骼 B", structure_type: "bone", ontology: "example", ontology_version: "1", laterality: "left", review_status: "reviewed", reviewer: "r1", source }
    ], relationships: [
      { id: "edge-reviewed", from_node: "joint-a", relationship: "part_of", to_node: "bone-a", review_status: "reviewed", reviewer: "r1", source },
      { id: "edge-candidate", from_node: "joint-a", relationship: "part_of", to_node: "bone-b", review_status: "candidate", reviewer: null, source }
    ] });
    const neighborhood = getReviewedAnatomyNeighborhood(anatomy, "joint-a");
    expect(neighborhood.node.id).toBe("joint-a");
    expect(neighborhood.relationships.map((edge) => edge.id)).toEqual(["edge-reviewed"]);
    expect(() => getReviewedAnatomyNeighborhood(anatomy, "missing")).toThrow(/找不到已审核/);
  });
});