export type HumanAnatomyStructureType = "bone" | "joint" | "muscle" | "tendon" | "ligament" | "cartilage" | "region" | "other";
export type HumanAnatomyReviewStatus = "candidate" | "reviewed" | "rejected";
export type HumanAnatomyRelationshipType = "articulates_with" | "originates_at" | "inserts_at" | "spans" | "attaches_to" | "stabilizes" | "connects_to" | "part_of";
export type HumanAnatomySource = {
  url: string;
  title: string;
  license: string;
  version: string;
  evidence: string;
};
export type HumanAnatomyNode = {
  id: string;
  label: string;
  structure_type: HumanAnatomyStructureType;
  ontology: string;
  ontology_version: string;
  laterality: "left" | "right" | "midline" | "bilateral" | "unspecified";
  review_status: HumanAnatomyReviewStatus;
  reviewer: string | null;
  source: HumanAnatomySource;
};
export type HumanAnatomyRelationship = {
  id: string;
  from_node: string;
  relationship: HumanAnatomyRelationshipType;
  to_node: string;
  review_status: HumanAnatomyReviewStatus;
  reviewer: string | null;
  source: HumanAnatomySource;
};
export type HumanAnatomyGraph = { schema_version: 1; nodes: HumanAnatomyNode[]; relationships: HumanAnatomyRelationship[] };

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
function nonEmpty(value: unknown): value is string {
  return typeof value === "string" && value.trim().length > 0;
}
function member<T extends string>(value: unknown, allowed: readonly T[]): value is T {
  return typeof value === "string" && allowed.includes(value as T);
}
const STRUCTURES: readonly HumanAnatomyStructureType[] = ["bone", "joint", "muscle", "tendon", "ligament", "cartilage", "region", "other"];
const STATUSES: readonly HumanAnatomyReviewStatus[] = ["candidate", "reviewed", "rejected"];
const LATERALITIES = ["left", "right", "midline", "bilateral", "unspecified"] as const;
const RELATIONSHIPS: readonly HumanAnatomyRelationshipType[] = ["articulates_with", "originates_at", "inserts_at", "spans", "attaches_to", "stabilizes", "connects_to", "part_of"];

function validateSource(value: unknown, label: string): HumanAnatomySource {
  if (!isRecord(value) || !nonEmpty(value.url) || !nonEmpty(value.title) || !nonEmpty(value.license) ||
      !nonEmpty(value.version) || !nonEmpty(value.evidence)) {
    throw new Error(`${label}缺少来源、许可证、版本或证据定位`);
  }
  let url: URL;
  try { url = new URL(value.url); } catch { throw new Error(`${label}来源地址无效`); }
  if (url.protocol !== "https:" && url.protocol !== "http:") throw new Error(`${label}来源地址必须使用 HTTP(S)`);
  return { url: url.toString(), title: value.title, license: value.license, version: value.version, evidence: value.evidence };
}
function validateReview(status: unknown, reviewer: unknown, label: string): { status: HumanAnatomyReviewStatus; reviewer: string | null } {
  if (!member(status, STATUSES) || !(reviewer === null || nonEmpty(reviewer))) throw new Error(`${label}审核状态无效`);
  if (status === "reviewed" && !nonEmpty(reviewer)) throw new Error(`${label}已审核记录必须填写审核人`);
  return { status, reviewer };
}

/** Validate a provenance-backed anatomy graph. This checks data integrity, not medical truth. */
export function validateHumanAnatomyGraph(value: unknown): HumanAnatomyGraph {
  if (!isRecord(value) || value.schema_version !== 1 || !Array.isArray(value.nodes) || !Array.isArray(value.relationships)) {
    throw new Error("人体解剖关系图版本或数据结构无效");
  }
  const nodes: HumanAnatomyNode[] = [];
  const byId = new Map<string, HumanAnatomyNode>();
  for (let index = 0; index < value.nodes.length; index += 1) {
    const raw = value.nodes[index];
    const label = `人体结构节点第 ${index + 1} 项`;
    if (!isRecord(raw) || !nonEmpty(raw.id) || !nonEmpty(raw.label) || !member(raw.structure_type, STRUCTURES) ||
        !nonEmpty(raw.ontology) || !nonEmpty(raw.ontology_version) || !member(raw.laterality, LATERALITIES)) {
      throw new Error(`${label}字段无效`);
    }
    const review = validateReview(raw.review_status, raw.reviewer, label);
    if (byId.has(raw.id)) throw new Error(`${label}标识重复`);
    const node: HumanAnatomyNode = {
      id: raw.id, label: raw.label, structure_type: raw.structure_type, ontology: raw.ontology,
      ontology_version: raw.ontology_version, laterality: raw.laterality,
      review_status: review.status, reviewer: review.reviewer, source: validateSource(raw.source, label)
    };
    nodes.push(node); byId.set(node.id, node);
  }
  const relationships: HumanAnatomyRelationship[] = [];
  const relationshipIds = new Set<string>();
  const signatures = new Set<string>();
  for (let index = 0; index < value.relationships.length; index += 1) {
    const raw = value.relationships[index];
    const label = `人体结构关系第 ${index + 1} 项`;
    if (!isRecord(raw) || !nonEmpty(raw.id) || !nonEmpty(raw.from_node) || !nonEmpty(raw.to_node) ||
        !member(raw.relationship, RELATIONSHIPS)) throw new Error(`${label}字段无效`);
    const review = validateReview(raw.review_status, raw.reviewer, label);
    if (relationshipIds.has(raw.id)) throw new Error(`${label}标识重复`);
    if (raw.from_node === raw.to_node) throw new Error(`${label}不能连接自身`);
    const from = byId.get(raw.from_node); const to = byId.get(raw.to_node);
    if (!from || !to) throw new Error(`${label}引用了不存在的结构节点`);
    if (raw.review_status === "reviewed" && (from.review_status !== "reviewed" || to.review_status !== "reviewed")) {
      throw new Error(`${label}已审核关系的两端节点也必须已审核`);
    }
    const allowed =
      (raw.relationship === "articulates_with" && from.structure_type === "bone" && to.structure_type === "bone") ||
      ((raw.relationship === "originates_at" || raw.relationship === "inserts_at") && from.structure_type === "muscle" && to.structure_type === "bone") ||
      (raw.relationship === "spans" && from.structure_type === "muscle" && to.structure_type === "joint") ||
      (raw.relationship === "stabilizes" && from.structure_type === "ligament" && to.structure_type === "joint") ||
      (raw.relationship === "attaches_to" && ["tendon", "ligament"].includes(from.structure_type) && ["bone", "muscle"].includes(to.structure_type)) ||
      (raw.relationship === "connects_to" && ["tendon", "ligament", "cartilage"].includes(from.structure_type)) ||
      raw.relationship === "part_of";
    if (!allowed) throw new Error(`${label}的关系类型与结构类别不匹配`);
    const signature = raw.relationship === "articulates_with"
      ? [raw.from_node, raw.to_node].sort().concat(raw.relationship).join("|")
      : [raw.from_node, raw.relationship, raw.to_node].join("|");
    if (signatures.has(signature)) throw new Error(`${label}关系重复`);
    relationshipIds.add(raw.id); signatures.add(signature);
    relationships.push({ id: raw.id, from_node: raw.from_node, relationship: raw.relationship, to_node: raw.to_node,
      review_status: review.status, reviewer: review.reviewer, source: validateSource(raw.source, label) });
  }
  return { schema_version: 1, nodes, relationships };
}

/** Return only reviewed relationships whose two endpoint nodes are also reviewed. */
export function buildReviewedHumanAnatomyGraph(graph: HumanAnatomyGraph): HumanAnatomyGraph {
  // 在公开投影边界重新验证运行时输入，避免 JSON 或类型强制转换绕过图谱完整性检查。
  const validatedGraph = validateHumanAnatomyGraph(graph);
  const nodes = validatedGraph.nodes.filter((node) => node.review_status === "reviewed");
  const nodeIds = new Set(nodes.map((node) => node.id));
  const relationships = graph.relationships.filter((edge) => edge.review_status === "reviewed" &&
    nodeIds.has(edge.from_node) && nodeIds.has(edge.to_node));
  return { schema_version: 1, nodes, relationships };
}

/** Candidate data is inspectable but is never merged into the reviewed graph. */
export function buildCandidateHumanAnatomyGraph(graph: HumanAnatomyGraph): HumanAnatomyGraph {
  // 候选视图同样是公开数据入口，必须先验证结构、来源和关系端点。
  const validatedGraph = validateHumanAnatomyGraph(graph);
  const relationships = validatedGraph.relationships.filter((edge) => edge.review_status === "candidate");
  const referencedNodeIds = new Set(relationships.flatMap((edge) => [edge.from_node, edge.to_node]));
  // Keep reviewed endpoints as context: a candidate relationship may connect
  // two already-reviewed structures and must remain inspectable, never promoted.
  const nodes = validatedGraph.nodes.filter((node) => node.review_status === "candidate" || referencedNodeIds.has(node.id));
  return { schema_version: 1, nodes, relationships };
}