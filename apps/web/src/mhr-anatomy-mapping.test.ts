import { describe, expect, it } from "vitest";
import { validateMhrRigMetadata } from "./mhr-rig-metadata";
import { buildCandidateMhrAnatomyIndex, buildReviewedMhrAnatomyIndex, summarizeMhrAnatomyMappingCoverage, validateMhrAnatomyMappingSet } from "./mhr-anatomy-mapping";

function rig() {
  const parents = Array.from({ length: 127 }, (_, index) => index === 0 ? -1 : index - 1);
  return validateMhrRigMetadata({
    rig_skeleton_available: true, rig_joint_count: 127,
    rig_joints: parents.map((parent, index) => ({
      index, name: `joint_${index}`, parent_index: parent,
      parent_name: parent >= 0 ? `joint_${parent}` : null,
      child_indices: index < 126 ? [index + 1] : [],
      child_count: index < 126 ? 1 : 0, is_leaf: index === 126,
      depth: index, subtree_joint_count: 127 - index
    }))
  });
}

function mapping(overrides: Record<string, unknown> = {}) {
  return {
    rig_joint_name: "joint_12", anatomy_id: "FMA:000000", anatomy_label: "示例解剖结构",
    structure_type: "joint", ontology: "Foundational Model of Anatomy", ontology_version: "example-version",
    source_url: "https://example.org/anatomy/concept", source_title: "示例术语来源",
    source_license: "示例许可，待正式核验", source_evidence: "示例证据定位；不是实际解剖映射。",
    mapping_method: "manual_expert", review_status: "reviewed", laterality: "unspecified",
    confidence: 0.9, reviewer: "anatomy-reviewer", ...overrides
  };
}

describe("MHR anatomy mapping provenance contract", () => {
  it("accepts sourced reviewed mappings linked to a known rig joint", () => {
    const result = validateMhrAnatomyMappingSet({ schema_version: 1, rig_joint_count: 127, mappings: [mapping()] }, rig());
    expect(result.mappings).toHaveLength(1);
    expect(buildReviewedMhrAnatomyIndex(result).get("joint_12")?.[0].anatomy_id).toBe("FMA:000000");
  });

  it("keeps candidates separate from confirmed anatomy", () => {
    const result = validateMhrAnatomyMappingSet({
      schema_version: 1, rig_joint_count: 127,
      mappings: [mapping({ review_status: "candidate", mapping_method: "algorithmic_candidate", reviewer: null })]
    }, rig());
    expect(buildReviewedMhrAnatomyIndex(result).size).toBe(0);
    expect(buildCandidateMhrAnatomyIndex(result).get("joint_12")).toHaveLength(1);
  });

  it("rejects unknown joints, malformed sources, and unsupported schemes", () => {
    expect(() => validateMhrAnatomyMappingSet({ schema_version: 1, rig_joint_count: 127, mappings: [mapping({ rig_joint_name: "guessed_joint" })] }, rig())).toThrow(/未知关节/);
    expect(() => validateMhrAnatomyMappingSet({ schema_version: 1, rig_joint_count: 127, mappings: [mapping({ source_url: "javascript:alert(1)" })] }, rig())).toThrow(/HTTP/);
    expect(() => validateMhrAnatomyMappingSet({ schema_version: 1, rig_joint_count: 127, mappings: [mapping({ source_url: "not a url" })] }, rig())).toThrow(/来源地址无效/);
  });

  it("rejects promotion without reviewer evidence and algorithmic-only review", () => {
    expect(() => validateMhrAnatomyMappingSet({
      schema_version: 1, rig_joint_count: 127, mappings: [mapping({ reviewer: null })]
    }, rig())).toThrow(/审核责任人/);
    expect(() => validateMhrAnatomyMappingSet({
      schema_version: 1, rig_joint_count: 127,
      mappings: [mapping({ mapping_method: "algorithmic_candidate" })]
    }, rig())).toThrow(/算法候选标记为已审核/);
  });

  it("rejects duplicate concepts, invalid confidence, and missing license provenance", () => {
    expect(() => validateMhrAnatomyMappingSet({
      schema_version: 1, rig_joint_count: 127, mappings: [mapping(), mapping()]
    }, rig())).toThrow(/重复/);
    expect(() => validateMhrAnatomyMappingSet({
      schema_version: 1, rig_joint_count: 127, mappings: [mapping({ confidence: 1.1 })]
    }, rig())).toThrow(/缺少有效字段/);
    expect(() => validateMhrAnatomyMappingSet({
      schema_version: 1, rig_joint_count: 127, mappings: [mapping({ source_license: "" })]
    }, rig())).toThrow(/缺少有效字段/);
  });
});

describe("MHR 127-joint anatomy mapping coverage", () => {
  it("separates reviewed coverage from candidates, rejections and missing joints", () => {
    const result = validateMhrAnatomyMappingSet({
      schema_version: 1, rig_joint_count: 127,
      mappings: [
        mapping({ rig_joint_name: "joint_12" }),
        mapping({ rig_joint_name: "joint_13", anatomy_id: "FMA:000001", review_status: "candidate", mapping_method: "algorithmic_candidate", reviewer: null }),
        mapping({ rig_joint_name: "joint_14", anatomy_id: "FMA:000002", review_status: "rejected" })
      ]
    }, rig());
    const coverage = summarizeMhrAnatomyMappingCoverage(result, rig());
    expect(coverage.rig_joint_count).toBe(127);
    expect(coverage.mapped_joint_count).toBe(3);
    expect(coverage.reviewed_joint_count).toBe(1);
    expect(coverage.candidate_joint_count).toBe(1);
    expect(coverage.rejected_joint_count).toBe(1);
    expect(coverage.reviewed_mapping_count).toBe(1);
    expect(coverage.reviewed_coverage_ratio).toBe(1 / 127);
    expect(coverage.unmapped_joint_names).toHaveLength(124);
    expect(coverage.unresolved_joint_names).toHaveLength(126);
  });

  it("does not mark a joint unresolved when it has at least one reviewed mapping", () => {
    const result = validateMhrAnatomyMappingSet({
      schema_version: 1, rig_joint_count: 127,
      mappings: [
        mapping({ rig_joint_name: "joint_12" }),
        mapping({ rig_joint_name: "joint_12", anatomy_id: "FMA:000001", laterality: "left", review_status: "candidate", mapping_method: "algorithmic_candidate", reviewer: null })
      ]
    }, rig());
    const coverage = summarizeMhrAnatomyMappingCoverage(result, rig());
    expect(coverage.reviewed_joint_count).toBe(1);
    expect(coverage.unresolved_joint_names).not.toContain("joint_12");
  });

  it("reports all joints unresolved when no provenance-backed mapping exists", () => {
    const result = validateMhrAnatomyMappingSet({ schema_version: 1, rig_joint_count: 127, mappings: [] }, rig());
    const coverage = summarizeMhrAnatomyMappingCoverage(result, rig());
    expect(coverage.mapped_joint_count).toBe(0);
    expect(coverage.reviewed_coverage_ratio).toBe(0);
    expect(coverage.unmapped_joint_names).toHaveLength(127);
    expect(coverage.unresolved_joint_names).toHaveLength(127);
  });
});
