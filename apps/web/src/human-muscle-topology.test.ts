import { describe, expect, it } from "vitest";
import { validateHumanAnatomyGraph } from "./human-anatomy-graph";
import { buildReviewedHumanMuscleTopology } from "./human-muscle-topology";

const source = { url: "https://example.org/anatomy", title: "示例来源", license: "示例许可，待核验", version: "example-v1", evidence: "测试占位数据，不代表真实解剖事实" };
function node(id: string, structure_type: string, review_status = "reviewed") {
  return { id, label: `示例${structure_type}-${id}`, structure_type, ontology: "example", ontology_version: "1",
    laterality: "unspecified", review_status, reviewer: review_status === "reviewed" ? "reviewer-1" : null, source };
}
function edge(id: string, from_node: string, relationship: string, to_node: string, review_status = "reviewed") {
  return { id, from_node, relationship, to_node, review_status, reviewer: review_status === "reviewed" ? "reviewer-1" : null, source };
}
function graph(nodes: unknown[], relationships: unknown[]) {
  return validateHumanAnatomyGraph({ schema_version: 1, nodes, relationships });
}

describe("reviewed human muscle structural topology", () => {
  it("revalidates runtime graph inputs instead of trusting TypeScript types", () => {
    const invalid = {
      schema_version: 1,
      nodes: [node("muscle-a", "muscle"), node("joint-a", "joint")],
      relationships: [edge("bad-direction", "joint-a", "spans", "muscle-a")]
    };
    expect(() => buildReviewedHumanMuscleTopology(invalid as unknown as ReturnType<typeof graph>))
      .toThrow(/关系类型与结构类别不匹配/);
  });

  it("rejects reviewed topology evidence with missing provenance at its public boundary", () => {
    const invalidEdge = edge("origin-a", "muscle-a", "originates_at", "bone-a");
    invalidEdge.source = { ...source, evidence: "" };
    const invalid = {
      schema_version: 1,
      nodes: [node("muscle-a", "muscle"), node("bone-a", "bone")],
      relationships: [invalidEdge]
    };
    expect(() => buildReviewedHumanMuscleTopology(invalid as unknown as ReturnType<typeof graph>))
      .toThrow(/来源、许可证/);
  });

  it("derives origin, insertion and spanned joints from reviewed relationships", () => {
    const result = buildReviewedHumanMuscleTopology(graph([
      node("muscle-a", "muscle"), node("bone-origin", "bone"), node("bone-insertion", "bone"), node("joint-a", "joint")
    ], [
      edge("origin-a", "muscle-a", "originates_at", "bone-origin"),
      edge("insert-a", "muscle-a", "inserts_at", "bone-insertion"),
      edge("span-a", "muscle-a", "spans", "joint-a")
    ]));
    expect(result).toEqual([{ muscle_id: "muscle-a", muscle_label: "示例muscle-muscle-a",
      origin_bone_ids: ["bone-origin"], insertion_bone_ids: ["bone-insertion"], spanned_joint_ids: ["joint-a"],
      topology_status: "structurally_connected", evidence_relationship_ids: ["insert-a", "origin-a", "span-a"] }]);
  });

  it("keeps incomplete reviewed muscles visible without inventing missing attachments", () => {
    const result = buildReviewedHumanMuscleTopology(graph([
      node("muscle-a", "muscle"), node("bone-origin", "bone")
    ], [edge("origin-a", "muscle-a", "originates_at", "bone-origin")]));
    expect(result[0]).toMatchObject({ origin_bone_ids: ["bone-origin"], insertion_bone_ids: [], spanned_joint_ids: [], topology_status: "incomplete" });
  });

  it("does not derive topology from rejected relationships", () => {
    const result = buildReviewedHumanMuscleTopology(graph([
      node("muscle-a", "muscle"), node("bone-origin", "bone"), node("bone-insertion", "bone"), node("joint-a", "joint")
    ], [
      edge("origin-a", "muscle-a", "originates_at", "bone-origin"),
      edge("insert-a", "muscle-a", "inserts_at", "bone-insertion", "rejected"),
      edge("span-a", "muscle-a", "spans", "joint-a")
    ]));
    expect(result[0]).toMatchObject({
      origin_bone_ids: ["bone-origin"], insertion_bone_ids: [], spanned_joint_ids: ["joint-a"],
      topology_status: "incomplete", evidence_relationship_ids: ["origin-a", "span-a"]
    });
  });

  it("excludes candidate muscles, endpoints and relationships", () => {
    const result = buildReviewedHumanMuscleTopology(graph([
      node("muscle-reviewed", "muscle"), node("muscle-candidate", "muscle", "candidate"),
      node("bone-a", "bone"), node("bone-b", "bone"), node("joint-a", "joint")
    ], [
      edge("origin-a", "muscle-reviewed", "originates_at", "bone-a"),
      edge("insert-a", "muscle-reviewed", "inserts_at", "bone-b"),
      edge("span-a", "muscle-reviewed", "spans", "joint-a"),
      edge("origin-candidate", "muscle-candidate", "originates_at", "bone-a", "candidate")
    ]));
    expect(result).toHaveLength(1);
    expect(result[0].muscle_id).toBe("muscle-reviewed");
    expect(result[0].evidence_relationship_ids).not.toContain("origin-candidate");
  });
});