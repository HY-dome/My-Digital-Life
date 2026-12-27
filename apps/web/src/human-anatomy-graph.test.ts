import { describe, expect, it } from "vitest";
import { buildCandidateHumanAnatomyGraph, buildReviewedHumanAnatomyGraph, validateHumanAnatomyGraph } from "./human-anatomy-graph";

const source = { url: "https://example.org/anatomy", title: "示例来源", license: "示例许可，待核验", version: "example-v1", evidence: "测试占位证据，不代表真实解剖结论" };
function node(id: string, structure_type: string, overrides: Record<string, unknown> = {}) {
  return { id, label: `示例${structure_type}`, structure_type, ontology: "example-ontology", ontology_version: "example-v1",
    laterality: "unspecified", review_status: "reviewed", reviewer: "reviewer-1", source, ...overrides };
}
function edge(id: string, from_node: string, relationship: string, to_node: string, overrides: Record<string, unknown> = {}) {
  return { id, from_node, relationship, to_node, review_status: "reviewed", reviewer: "reviewer-1", source, ...overrides };
}
function graph(nodes: unknown[], relationships: unknown[] = []) {
  return validateHumanAnatomyGraph({ schema_version: 1, nodes, relationships });
}

describe("provenance-backed human anatomy graph", () => {
  it("accepts a reviewed muscle-bone-joint relationship graph", () => {
    const result = graph([
      node("muscle-a", "muscle"), node("bone-a", "bone"), node("bone-b", "bone"), node("joint-a", "joint"),
    ], [
      edge("origin-a", "muscle-a", "originates_at", "bone-a"),
      edge("insert-a", "muscle-a", "inserts_at", "bone-b"),
      edge("span-a", "muscle-a", "spans", "joint-a"),
      edge("articulation-a", "bone-a", "articulates_with", "bone-b"),
    ]);
    expect(result.nodes).toHaveLength(4);
    expect(buildReviewedHumanAnatomyGraph(result).relationships).toHaveLength(4);
  });

  it("keeps candidate nodes and edges out of the reviewed graph", () => {
    const result = graph([
      node("muscle-a", "muscle", { review_status: "candidate", reviewer: null }),
      node("bone-a", "bone", { review_status: "candidate", reviewer: null }),
    ], [edge("edge-a", "muscle-a", "originates_at", "bone-a", { review_status: "candidate", reviewer: null })]);
    expect(buildReviewedHumanAnatomyGraph(result).nodes).toHaveLength(0);
    expect(buildCandidateHumanAnatomyGraph(result).relationships).toHaveLength(1);
  });

  it("keeps candidate relationships between reviewed endpoints inspectable but out of the reviewed graph", () => {
    const result = graph([
      node("muscle-a", "muscle"), node("bone-a", "bone")
    ], [edge("candidate-origin", "muscle-a", "originates_at", "bone-a", {
      review_status: "candidate", reviewer: null
    })]);
    const candidates = buildCandidateHumanAnatomyGraph(result);
    expect(candidates.nodes.map((item) => item.id).sort()).toEqual(["bone-a", "muscle-a"]);
    expect(candidates.relationships.map((item) => item.id)).toEqual(["candidate-origin"]);
    expect(buildReviewedHumanAnatomyGraph(result).relationships).toHaveLength(0);
  });

  it("rejects missing endpoints, self-links and duplicate relationships", () => {
    expect(() => graph([node("muscle-a", "muscle")], [edge("e1", "muscle-a", "originates_at", "missing")])).toThrow(/不存在/);
    expect(() => graph([node("bone-a", "bone")], [edge("e1", "bone-a", "articulates_with", "bone-a")])).toThrow(/自身/);
    expect(() => graph([node("muscle-a", "muscle"), node("bone-a", "bone")], [
      edge("e1", "muscle-a", "originates_at", "bone-a"), edge("e2", "muscle-a", "originates_at", "bone-a")
    ])).toThrow(/关系重复/);
    expect(() => graph([node("bone-a", "bone"), node("bone-b", "bone")], [
      edge("e1", "bone-a", "articulates_with", "bone-b"), edge("e2", "bone-b", "articulates_with", "bone-a")
    ])).toThrow(/关系重复/);
  });

  it("rejects relationships incompatible with endpoint structure types", () => {
    expect(() => graph([node("muscle-a", "muscle"), node("joint-a", "joint")],
      [edge("e1", "muscle-a", "articulates_with", "joint-a")])).toThrow(/不匹配/);
  });

  it("requires provenance and reviewer identity for reviewed records", () => {
    expect(() => graph([node("bone-a", "bone", { reviewer: null })])).toThrow(/必须填写审核人/);
    expect(() => graph([node("bone-a", "bone", { source: { ...source, license: "" } })])).toThrow(/来源、许可证/);
    expect(() => graph([node("bone-a", "bone", { source: { ...source, url: "javascript:alert(1)" } })])).toThrow(/HTTP/);
  });

  it("revalidates runtime input at both public graph projection boundaries", () => {
    const malformed = {
      schema_version: 1,
      nodes: [node("bone-a", "bone", { source: null })],
      relationships: []
    } as never;
    expect(() => buildReviewedHumanAnatomyGraph(malformed)).toThrow(/来源、许可证/);
    expect(() => buildCandidateHumanAnatomyGraph(malformed)).toThrow(/来源、许可证/);
  });

  it("does not allow a reviewed edge to promote candidate endpoints", () => {
    expect(() => graph([
      node("muscle-a", "muscle", { review_status: "candidate", reviewer: null }), node("bone-a", "bone")
    ], [edge("e1", "muscle-a", "originates_at", "bone-a")])).toThrow(/两端节点也必须已审核/);
  });
});