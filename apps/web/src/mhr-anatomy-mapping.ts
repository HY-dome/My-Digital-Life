import type { MhrRigMetadata } from "./mhr-rig-metadata";

export type MhrAnatomyMappingStatus = "candidate" | "reviewed" | "rejected";
export type MhrAnatomyMappingMethod = "manual_expert" | "upstream_documentation" | "algorithmic_candidate";
export type MhrAnatomyLaterality = "left" | "right" | "midline" | "bilateral" | "unspecified";
export type MhrAnatomyStructureType = "joint" | "bone" | "muscle" | "tendon" | "ligament" | "region" | "other";

export type MhrAnatomyMapping = {
  rig_joint_name: string;
  anatomy_id: string;
  anatomy_label: string;
  structure_type: MhrAnatomyStructureType;
  ontology: string;
  ontology_version: string;
  source_url: string;
  source_title: string;
  source_license: string;
  source_evidence: string;
  mapping_method: MhrAnatomyMappingMethod;
  review_status: MhrAnatomyMappingStatus;
  laterality: MhrAnatomyLaterality;
  confidence: number;
  reviewer: string | null;
};

export type MhrAnatomyMappingSet = {
  schema_version: 1;
  rig_joint_count: 127;
  mappings: MhrAnatomyMapping[];
};

function record(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function nonEmpty(value: unknown): value is string {
  return typeof value === "string" && value.trim().length > 0;
}

function oneOf<T extends string>(value: unknown, choices: readonly T[]): value is T {
  return typeof value === "string" && choices.includes(value as T);
}

const STRUCTURES: readonly MhrAnatomyStructureType[] = ["joint", "bone", "muscle", "tendon", "ligament", "region", "other"];
const METHODS: readonly MhrAnatomyMappingMethod[] = ["manual_expert", "upstream_documentation", "algorithmic_candidate"];
const STATUSES: readonly MhrAnatomyMappingStatus[] = ["candidate", "reviewed", "rejected"];
const LATERALITIES: readonly MhrAnatomyLaterality[] = ["left", "right", "midline", "bilateral", "unspecified"];

/** Validate provenance-backed anatomy mappings; never infer anatomy from rig names. */
export function validateMhrAnatomyMappingSet(value: unknown, rig: MhrRigMetadata): MhrAnatomyMappingSet {
  if (!record(value) || value.schema_version !== 1 || value.rig_joint_count !== 127 || !Array.isArray(value.mappings)) {
    throw new Error("人体解剖映射文件版本或骨架规模无效");
  }
  const jointNames = new Set(rig.rig_joints.map((joint) => joint.name));
  const identities = new Set<string>();
  const mappings: MhrAnatomyMapping[] = [];
  for (let index = 0; index < value.mappings.length; index += 1) {
    const raw = value.mappings[index];
    if (!record(raw) || !nonEmpty(raw.rig_joint_name) || !jointNames.has(raw.rig_joint_name) ||
        !nonEmpty(raw.anatomy_id) || !nonEmpty(raw.anatomy_label) ||
        !oneOf(raw.structure_type, STRUCTURES) || !nonEmpty(raw.ontology) ||
        !nonEmpty(raw.ontology_version) || !nonEmpty(raw.source_title) ||
        !nonEmpty(raw.source_license) || !nonEmpty(raw.source_evidence) ||
        !oneOf(raw.mapping_method, METHODS) || !oneOf(raw.review_status, STATUSES) ||
        !oneOf(raw.laterality, LATERALITIES) || typeof raw.confidence !== "number" ||
        !Number.isFinite(raw.confidence) || raw.confidence < 0 || raw.confidence > 1 ||
        !(raw.reviewer === null || nonEmpty(raw.reviewer))) {
      throw new Error(`人体解剖映射第 ${index + 1} 项缺少有效字段或引用了未知关节`);
    }
    let source: URL;
    try { source = new URL(String(raw.source_url)); } catch {
      throw new Error(`人体解剖映射第 ${index + 1} 项来源地址无效`);
    }
    if (source.protocol !== "https:" && source.protocol !== "http:") {
      throw new Error(`人体解剖映射第 ${index + 1} 项来源必须使用 HTTP(S)`);
    }
    if (raw.review_status === "reviewed" && !nonEmpty(raw.reviewer)) {
      throw new Error(`人体解剖映射第 ${index + 1} 项缺少审核责任人`);
    }
    if (raw.review_status === "reviewed" && raw.mapping_method === "algorithmic_candidate") {
      throw new Error(`人体解剖映射第 ${index + 1} 项不能仅凭算法候选标记为已审核`);
    }
    if (raw.review_status === "candidate" && raw.mapping_method === "manual_expert" && raw.reviewer === null) {
      throw new Error(`人体解剖映射第 ${index + 1} 项的人工候选必须记录审核责任人`);
    }
    const identity = [raw.rig_joint_name, raw.anatomy_id, raw.laterality].join("|");
    if (identities.has(identity)) throw new Error(`人体解剖映射第 ${index + 1} 项重复`);
    identities.add(identity);
    mappings.push({
      rig_joint_name: raw.rig_joint_name, anatomy_id: raw.anatomy_id, anatomy_label: raw.anatomy_label,
      structure_type: raw.structure_type, ontology: raw.ontology, ontology_version: raw.ontology_version,
      source_url: source.toString(), source_title: raw.source_title, source_license: raw.source_license,
      source_evidence: raw.source_evidence, mapping_method: raw.mapping_method, review_status: raw.review_status,
      laterality: raw.laterality, confidence: raw.confidence, reviewer: raw.reviewer
    });
  }
  return { schema_version: 1, rig_joint_count: 127, mappings };
}

/** Only reviewed mappings are promoted into the confirmed anatomy lookup. */
export function buildReviewedMhrAnatomyIndex(set: MhrAnatomyMappingSet): Map<string, MhrAnatomyMapping[]> {
  const index = new Map<string, MhrAnatomyMapping[]>();
  for (const mapping of set.mappings) {
    if (mapping.review_status !== "reviewed") continue;
    const entries = index.get(mapping.rig_joint_name) ?? [];
    entries.push(mapping);
    index.set(mapping.rig_joint_name, entries);
  }
  return index;
}

/** Candidate mappings remain separately visible and cannot be mistaken for confirmed anatomy. */
export function buildCandidateMhrAnatomyIndex(set: MhrAnatomyMappingSet): Map<string, MhrAnatomyMapping[]> {
  const index = new Map<string, MhrAnatomyMapping[]>();
  for (const mapping of set.mappings) {
    if (mapping.review_status !== "candidate") continue;
    const entries = index.get(mapping.rig_joint_name) ?? [];
    entries.push(mapping);
    index.set(mapping.rig_joint_name, entries);
  }
  return index;
}

export type MhrAnatomyMappingCoverage = {
  rig_joint_count: 127;
  mapped_joint_count: number;
  reviewed_joint_count: number;
  candidate_joint_count: number;
  rejected_joint_count: number;
  reviewed_mapping_count: number;
  candidate_mapping_count: number;
  rejected_mapping_count: number;
  reviewed_coverage_ratio: number;
  unmapped_joint_names: string[];
  unresolved_joint_names: string[];
};

/**
 * Summarize mapping coverage against the actual validated rig joint list.
 * Candidate and rejected entries never count as reviewed coverage.
 */
export function summarizeMhrAnatomyMappingCoverage(
  set: MhrAnatomyMappingSet,
  rig: MhrRigMetadata
): MhrAnatomyMappingCoverage {
  if (rig.rig_joint_count !== 127 || rig.rig_joints.length !== 127) {
    throw new Error("人体解剖映射覆盖统计要求真实骨架恰好包含 127 个关节");
  }
  const knownNames = new Set(rig.rig_joints.map((joint) => joint.name));
  const byJoint = new Map<string, Set<MhrAnatomyMappingStatus>>();
  for (const mapping of set.mappings) {
    if (!knownNames.has(mapping.rig_joint_name)) {
      throw new Error("人体解剖映射覆盖统计发现未知骨架关节");
    }
    const statuses = byJoint.get(mapping.rig_joint_name) ?? new Set<MhrAnatomyMappingStatus>();
    statuses.add(mapping.review_status);
    byJoint.set(mapping.rig_joint_name, statuses);
  }
  const reviewedMappingCount = set.mappings.filter((item) => item.review_status === "reviewed").length;
  const candidateMappingCount = set.mappings.filter((item) => item.review_status === "candidate").length;
  const rejectedMappingCount = set.mappings.filter((item) => item.review_status === "rejected").length;
  const reviewedJointNames = rig.rig_joints
    .filter((joint) => byJoint.get(joint.name)?.has("reviewed"))
    .map((joint) => joint.name);
  const candidateJointNames = rig.rig_joints
    .filter((joint) => byJoint.get(joint.name)?.has("candidate"))
    .map((joint) => joint.name);
  const rejectedJointNames = rig.rig_joints
    .filter((joint) => byJoint.get(joint.name)?.has("rejected"))
    .map((joint) => joint.name);
  const unmappedJointNames = rig.rig_joints
    .filter((joint) => !byJoint.has(joint.name))
    .map((joint) => joint.name);
  const unresolvedJointNames = rig.rig_joints
    .filter((joint) => !byJoint.get(joint.name)?.has("reviewed"))
    .map((joint) => joint.name);

  return {
    rig_joint_count: 127,
    mapped_joint_count: rig.rig_joints.length - unmappedJointNames.length,
    reviewed_joint_count: reviewedJointNames.length,
    candidate_joint_count: candidateJointNames.length,
    rejected_joint_count: rejectedJointNames.length,
    reviewed_mapping_count: reviewedMappingCount,
    candidate_mapping_count: candidateMappingCount,
    rejected_mapping_count: rejectedMappingCount,
    reviewed_coverage_ratio: reviewedJointNames.length / 127,
    unmapped_joint_names: unmappedJointNames,
    unresolved_joint_names: unresolvedJointNames
  };
}
