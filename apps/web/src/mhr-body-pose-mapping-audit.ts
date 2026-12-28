import type { RigSkeleton } from "./rig-retargeter";

export type MhrBodyPoseSourceBody = {
  bodyName: string;
  parentBodyName: string | null;
  jointNames: string[];
  restLocalPositionM: [number, number, number];
  restLocalQuaternion: [number, number, number, number];
};
export type MhrBodyPoseMappingEvidence = {
  sourceName: string; sourceVersion: string; sourceLocator: string; method: string;
  reviewedAt: string; reviewer: string; status: "unverified" | "verified";
};
export type MhrBodyPoseMapping = {
  sourceBodyName: string; sourceParentBodyName: string;
  targetMhrJointName: string; targetParentMhrJointName: string | null;
  sourceParentToTargetParentBasis: [number, number, number, number];
  sourceJointToTargetJointBasis: [number, number, number, number];
  translationScale: number; allowTranslation: boolean;
  evidence: MhrBodyPoseMappingEvidence;
  validationStatus: "pending" | "passed" | "failed";
  validationNotes?: string[];
};
export type ExplicitlyUnmappedSourceBody = { sourceBodyName: string; reason: string };
export type MhrBodyPoseMappingIssue = { code: string; mappingIndex?: number; message: string };
export type MhrBodyPoseMappingAudit = {
  status: "ready" | "incomplete" | "invalid";
  sourceBodyCount: number; targetJointCount: number; mappingCount: number;
  verifiedMappingCount: number; explicitlyUnmappedBodyCount: number;
  mappings: MhrBodyPoseMapping[]; unmappedBodies: ExplicitlyUnmappedSourceBody[];
  issues: MhrBodyPoseMappingIssue[]; execution: "not_executed";
};

const finiteTuple = (value: unknown, length: number): value is number[] =>
  Array.isArray(value) && value.length === length &&
  value.every(item => typeof item === "number" && Number.isFinite(item));
const nonEmpty = (value: unknown): value is string =>
  typeof value === "string" && value.trim().length > 0;

/** Audits explicit source-body to MHR-bone pose mappings; never infers anatomy or coordinate bases. */
export function auditMhrBodyPoseMappings(input: {
  sourceBodies: MhrBodyPoseSourceBody[];
  targetMhrRestRig: RigSkeleton;
  mappings: MhrBodyPoseMapping[];
  unmappedBodies: ExplicitlyUnmappedSourceBody[];
}): MhrBodyPoseMappingAudit {
  const issues: MhrBodyPoseMappingIssue[] = [];
  const add = (code: string, message: string, mappingIndex?: number) =>
    issues.push({ code, message, ...(mappingIndex === undefined ? {} : { mappingIndex }) });
  const sourceBodies = Array.isArray(input?.sourceBodies) ? input.sourceBodies : [];
  const targetJoints = input?.targetMhrRestRig?.joints ?? [];
  const mappings = Array.isArray(input?.mappings) ? input.mappings : [];
  const unmappedBodies = Array.isArray(input?.unmappedBodies) ? input.unmappedBodies : [];

  if (!Array.isArray(input?.sourceBodies) || sourceBodies.length === 0) add("SOURCE_BODIES_EMPTY", "源 body 清单不能为空");
  if (!Array.isArray(input?.targetMhrRestRig?.joints) || targetJoints.length !== 127) add("MHR_RIG_INVALID", "目标必须是经过结构审计的 MHR 127 关节静息 Rig");
  if (!Array.isArray(input?.mappings)) add("MAPPINGS_INVALID", "映射清单必须是数组");
  if (!Array.isArray(input?.unmappedBodies)) add("UNMAPPED_LIST_INVALID", "未映射 body 清单必须是数组");

  const sourceByName = new Map<string, MhrBodyPoseSourceBody>();
  const globalJointNames = new Set<string>();
  let sourceRoots = 0;
  for (const [index, body] of sourceBodies.entries()) {
    if (!body || !nonEmpty(body.bodyName) || sourceByName.has(body.bodyName)) {
      add("SOURCE_BODY_NAME_INVALID", `源 body 第 ${index} 项名称为空或重复`);
      continue;
    }
    sourceByName.set(body.bodyName, body);
    if (body.parentBodyName === null) sourceRoots++;
    if (!Array.isArray(body.jointNames) || body.jointNames.some(name => !nonEmpty(name))) {
      add("SOURCE_BODY_JOINTS_INVALID", `源 body ${body.bodyName} 的 jointNames 无效`);
    } else {
      for (const jointName of body.jointNames) {
        if (globalJointNames.has(jointName)) add("SOURCE_JOINT_DUPLICATED", `源 joint 被多个 body 重复声明：${jointName}`);
        globalJointNames.add(jointName);
      }
    }
    if (!finiteTuple(body.restLocalPositionM, 3) || !finiteTuple(body.restLocalQuaternion, 4) ||
        Math.abs(Math.hypot(...(body.restLocalQuaternion ?? [])) - 1) > 1e-3) {
      add("SOURCE_REST_POSE_INVALID", `源 body ${body.bodyName} 的静息局部姿态无效`);
    }
  }
  if (sourceBodies.length > 0 && sourceRoots !== 1) add("SOURCE_ROOT_INVALID", "源 body 层级必须且只能有一个根节点");
  for (const body of sourceBodies) {
    if (body?.parentBodyName !== null && !sourceByName.has(body?.parentBodyName ?? "")) {
      add("SOURCE_PARENT_MISSING", `源 body ${body?.bodyName ?? "unknown"} 的父 body 不存在`);
    }
  }
  const sourceStates = new Map<string, number>();
  const visitSource = (name: string): void => {
    const state = sourceStates.get(name) ?? 0;
    if (state === 1) throw new Error("源 body 层级存在循环");
    if (state === 2) return;
    sourceStates.set(name, 1);
    const parent = sourceByName.get(name)?.parentBodyName;
    if (parent && sourceByName.has(parent)) visitSource(parent);
    sourceStates.set(name, 2);
  };
  try { for (const name of sourceByName.keys()) visitSource(name); }
  catch { add("SOURCE_HIERARCHY_CYCLE", "源 body 父子层级存在循环"); }

  const targetByName = new Map<string, number>();
  let targetRoots = 0;
  for (const [index, joint] of targetJoints.entries()) {
    if (!joint || !nonEmpty(joint.name) || targetByName.has(joint.name)) {
      add("TARGET_JOINT_INVALID", `MHR 静息 Rig 第 ${index} 项名称为空或重复`);
      continue;
    }
    targetByName.set(joint.name, index);
    if (joint.parentIndex === -1) targetRoots++;
    if (!Number.isInteger(joint.parentIndex) || joint.parentIndex < -1 ||
        joint.parentIndex >= targetJoints.length || joint.parentIndex === index) {
      add("TARGET_PARENT_INVALID", `MHR 目标关节 ${joint.name} 的父索引无效`);
    }
    if (!finiteTuple(joint.position, 3) || !finiteTuple(joint.quaternion, 4) ||
        !finiteTuple(joint.scale, 3) || Math.abs(Math.hypot(...joint.quaternion) - 1) > 1e-3 ||
        (Array.isArray(joint.scale) && joint.scale.some(component => component <= 0))) {
      add("TARGET_REST_POSE_INVALID", `MHR 目标关节 ${joint.name} 的静息姿态无效`);
    }
  }
  if (targetJoints.length > 0 && targetRoots !== 1) add("TARGET_ROOT_INVALID", "MHR 静息 Rig 必须且只能有一个根节点");
  const targetStates = new Array(targetJoints.length).fill(0);
  const visitTarget = (index: number): void => {
    if (targetStates[index] === 1) throw new Error("目标骨架存在循环");
    if (targetStates[index] === 2) return;
    targetStates[index] = 1;
    const parent = targetJoints[index]?.parentIndex;
    if (Number.isInteger(parent) && parent >= 0 && parent < targetJoints.length) visitTarget(parent);
    targetStates[index] = 2;
  };
  try { targetJoints.forEach((_, index) => visitTarget(index)); }
  catch { add("TARGET_HIERARCHY_CYCLE", "MHR 目标骨架父子关系存在循环"); }

  const sourceUsed = new Set<string>();
  const targetUsed = new Set<string>();
  const unmappedByName = new Map<string, string>();
  for (const [index, item] of unmappedBodies.entries()) {
    if (!item || !nonEmpty(item.sourceBodyName) || !nonEmpty(item.reason) || unmappedByName.has(item.sourceBodyName)) {
      add("UNMAPPED_BODY_INVALID", `未映射 body 第 ${index} 项必须有唯一名称和明确原因`);
      continue;
    }
    if (!sourceByName.has(item.sourceBodyName)) add("UNMAPPED_BODY_UNKNOWN", `未映射清单包含未知源 body：${item.sourceBodyName}`);
    unmappedByName.set(item.sourceBodyName, item.reason);
  }

  let verifiedMappingCount = 0;
  for (const [index, mapping] of mappings.entries()) {
    if (!mapping) { add("MAPPING_ENTRY_INVALID", "映射条目不能为空", index); continue; }
    const source = sourceByName.get(mapping.sourceBodyName);
    const targetIndex = targetByName.get(mapping.targetMhrJointName);
    if (!source || mapping.sourceBodyName === "world") add("SOURCE_BODY_NOT_FOUND", `源 body 不存在或不能映射 world：${mapping.sourceBodyName}`, index);
    else if (sourceUsed.has(mapping.sourceBodyName)) add("SOURCE_BODY_DUPLICATED", `源 body 重复映射：${mapping.sourceBodyName}`, index);
    else sourceUsed.add(mapping.sourceBodyName);
    if (targetIndex === undefined) add("TARGET_JOINT_NOT_FOUND", `目标 MHR 关节不存在：${mapping.targetMhrJointName}`, index);
    else if (targetUsed.has(mapping.targetMhrJointName)) add("TARGET_JOINT_DUPLICATED", `目标 MHR 关节重复占用：${mapping.targetMhrJointName}`, index);
    else targetUsed.add(mapping.targetMhrJointName);
    if (source && mapping.sourceParentBodyName !== source.parentBodyName) add("SOURCE_PARENT_MISMATCH", `源 body 父级声明不匹配：${mapping.sourceBodyName}`, index);
    if (targetIndex !== undefined) {
      const parentIndex = targetJoints[targetIndex].parentIndex;
      const actualParent = parentIndex === -1 ? null : targetJoints[parentIndex]?.name ?? "__invalid_parent__";
      if (mapping.targetParentMhrJointName !== actualParent) add("TARGET_PARENT_MISMATCH", `目标 MHR 关节父级声明不匹配：${mapping.targetMhrJointName}`, index);
    }
    if (!finiteTuple(mapping.sourceParentToTargetParentBasis, 4) ||
        Math.abs(Math.hypot(...(mapping.sourceParentToTargetParentBasis ?? [])) - 1) > 1e-3 ||
        !finiteTuple(mapping.sourceJointToTargetJointBasis, 4) ||
        Math.abs(Math.hypot(...(mapping.sourceJointToTargetJointBasis ?? [])) - 1) > 1e-3) {
      add("BASIS_INVALID", "源父级坐标基和源关节局部坐标基到目标对应坐标基的四元数都必须归一化", index);
    }
    if (!Number.isFinite(mapping.translationScale) || mapping.translationScale < 0 ||
        typeof mapping.allowTranslation !== "boolean") add("TRANSLATION_POLICY_INVALID", "平移策略必须显式声明非负比例及 allowTranslation", index);
    const evidence = mapping.evidence;
    const evidenceFields = [evidence?.sourceName, evidence?.sourceVersion, evidence?.sourceLocator,
      evidence?.method, evidence?.reviewedAt, evidence?.reviewer];
    const evidenceComplete = evidenceFields.every(nonEmpty);
    if (!evidenceComplete || evidence?.status !== "verified") add("PROVENANCE_UNVERIFIED", "来源证据不完整或尚未标记 verified", index);
    if (mapping.validationStatus !== "passed") add("VALIDATION_NOT_PASSED", "body-pose 映射尚未通过独立数值/解剖验证", index);
    if (!issues.some(issue => issue.mappingIndex === index) && evidenceComplete &&
        evidence?.status === "verified" && mapping.validationStatus === "passed") verifiedMappingCount++;
  }

  for (const [index, mapping] of mappings.entries()) {
    if (!mapping || !nonEmpty(mapping.sourceBodyName)) continue;
    const sourceParent = mapping.sourceParentBodyName;
    if (sourceParent === "world") {
      const targetParentIndex = targetByName.get(mapping.targetParentMhrJointName ?? "");
      if (targetParentIndex === undefined || targetJoints[targetParentIndex]?.parentIndex !== -1) {
        add("MAPPING_PARENT_CLOSURE_INVALID",
          `源 body ${mapping.sourceBodyName} 的直接父级是 world，目标父级必须是 MHR 根关节`, index);
      }
    } else {
      const parentMapping = mappings.find(item => item?.sourceBodyName === sourceParent);
      if (!parentMapping || parentMapping.targetMhrJointName !== mapping.targetParentMhrJointName) {
        add("MAPPING_PARENT_CLOSURE_INVALID",
          `源 body ${mapping.sourceBodyName} 的父级 ${sourceParent} 必须映射到目标父关节 ${mapping.targetParentMhrJointName}`, index);
      }
    }
  }

  for (const body of sourceBodies) {
    if (!body || body.bodyName === "world") continue;
    const mapped = sourceUsed.has(body.bodyName);
    const explicitlyUnmapped = unmappedByName.has(body.bodyName);
    if (mapped && explicitlyUnmapped) add("SOURCE_BODY_CONFLICT", `源 body 同时被映射和标记未映射：${body.bodyName}`);
    else if (!mapped && !explicitlyUnmapped) add("SOURCE_BODY_DISPOSITION_MISSING", `源 body 必须映射或提供明确未映射原因：${body.bodyName}`);
  }

  const invalidCodes = new Set([
    "SOURCE_BODIES_EMPTY", "MHR_RIG_INVALID", "SOURCE_BODY_NAME_INVALID", "SOURCE_PARENT_MISSING",
    "SOURCE_ROOT_INVALID", "SOURCE_HIERARCHY_CYCLE", "TARGET_JOINT_INVALID", "TARGET_PARENT_INVALID",
    "TARGET_REST_POSE_INVALID", "TARGET_ROOT_INVALID", "TARGET_HIERARCHY_CYCLE", "SOURCE_REST_POSE_INVALID",
    "SOURCE_BODY_NOT_FOUND", "SOURCE_BODY_DUPLICATED", "TARGET_JOINT_NOT_FOUND", "TARGET_JOINT_DUPLICATED",
    "SOURCE_PARENT_MISMATCH", "TARGET_PARENT_MISMATCH", "BASIS_INVALID", "TRANSLATION_POLICY_INVALID",
    "UNMAPPED_BODY_INVALID", "UNMAPPED_BODY_UNKNOWN", "SOURCE_BODY_CONFLICT", "SOURCE_JOINT_DUPLICATED",
    "MAPPING_PARENT_CLOSURE_INVALID"
  ]);
  const invalid = issues.some(issue => invalidCodes.has(issue.code));
  const status = invalid ? "invalid" : issues.length > 0 || mappings.length === 0 ? "incomplete" : "ready";
  return {
    status, sourceBodyCount: sourceBodies.length, targetJointCount: targetJoints.length,
    mappingCount: mappings.length, verifiedMappingCount,
    explicitlyUnmappedBodyCount: unmappedByName.size,
    mappings, unmappedBodies, issues, execution: "not_executed"
  };
}
