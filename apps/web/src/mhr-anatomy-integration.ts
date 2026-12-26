import type { MhrRigMetadata } from "./mhr-rig-metadata";
import type { MhrAnatomyMappingSet, MhrAnatomyMapping } from "./mhr-anatomy-mapping";
import type { HumanAnatomyGraph, HumanAnatomyNode, HumanAnatomyRelationship } from "./human-anatomy-graph";

export type MhrRigAnatomyLink = {
  rig_joint_index: number;
  rig_joint_name: string;
  anatomy_node_id: string;
  anatomy_label: string;
  structure_type: MhrAnatomyMapping["structure_type"];
  laterality: MhrAnatomyMapping["laterality"];
  ontology: string;
  ontology_version: string;
  mapping_confidence: number;
  mapping_source_url: string;
  mapping_source_title: string;
  mapping_source_license: string;
  mapping_source_evidence: string;
  mapping_reviewer: string;
};

export type MhrAnatomyIntegration = {
  schema_version: 1;
  links: MhrRigAnatomyLink[];
};

/**
 * Join rig joints to reviewed anatomy graph nodes only through explicit,
 * provenance-backed mapping records. This function never infers anatomy.
 */
export function buildReviewedMhrAnatomyIntegration(
  rig: MhrRigMetadata,
  mappings: MhrAnatomyMappingSet,
  graph: HumanAnatomyGraph
): MhrAnatomyIntegration {
  const rigIndex = new Map(rig.rig_joints.map((joint) => [joint.name, joint.index]));
  const nodes = new Map(graph.nodes.map((node) => [node.id, node]));
  const links: MhrRigAnatomyLink[] = [];
  const seen = new Set<string>();

  for (const mapping of mappings.mappings) {
    if (mapping.review_status !== "reviewed") continue;
    const rigJointIndex = rigIndex.get(mapping.rig_joint_name);
    if (rigJointIndex === undefined) throw new Error(`已审核映射引用未知 MHR 关节：${mapping.rig_joint_name}`);
    const node = nodes.get(mapping.anatomy_id);
    if (!node) throw new Error(`已审核映射缺少人体结构节点：${mapping.anatomy_id}`);
    if (node.review_status !== "reviewed") throw new Error(`已审核映射不能连接未审核结构节点：${mapping.anatomy_id}`);
    if (node.label !== mapping.anatomy_label || node.structure_type !== mapping.structure_type ||
        node.laterality !== mapping.laterality || node.ontology !== mapping.ontology ||
        node.ontology_version !== mapping.ontology_version) {
      throw new Error(`MHR 映射与人体结构节点的术语、类别或侧别不一致：${mapping.anatomy_id}`);
    }
    const identity = [mapping.rig_joint_name, mapping.anatomy_id, mapping.laterality].join("|");
    if (seen.has(identity)) throw new Error(`MHR 解剖整合关系重复：${identity}`);
    seen.add(identity);
    if (!mapping.reviewer) throw new Error(`已审核 MHR 映射缺少审核责任人：${identity}`);
    links.push({
      rig_joint_index: rigJointIndex, rig_joint_name: mapping.rig_joint_name,
      anatomy_node_id: node.id, anatomy_label: node.label, structure_type: mapping.structure_type,
      laterality: mapping.laterality, ontology: mapping.ontology, ontology_version: mapping.ontology_version,
      mapping_confidence: mapping.confidence, mapping_source_url: mapping.source_url,
      mapping_source_title: mapping.source_title, mapping_source_license: mapping.source_license,
      mapping_source_evidence: mapping.source_evidence, mapping_reviewer: mapping.reviewer
    });
  }

  return { schema_version: 1, links };
}

/** Resolve reviewed structural relationships adjacent to a linked anatomy node. */
export function getReviewedAnatomyNeighborhood(
  graph: HumanAnatomyGraph,
  nodeId: string
): { node: HumanAnatomyNode; relationships: HumanAnatomyRelationship[] } {
  const node = graph.nodes.find((entry) => entry.id === nodeId && entry.review_status === "reviewed");
  if (!node) throw new Error(`找不到已审核人体结构节点：${nodeId}`);
  const relationships = graph.relationships.filter((edge) => edge.review_status === "reviewed" &&
    (edge.from_node === nodeId || edge.to_node === nodeId));
  return { node, relationships };
}