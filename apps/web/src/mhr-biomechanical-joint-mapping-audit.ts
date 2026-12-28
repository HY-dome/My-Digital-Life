import type { RigSkeleton } from "./rig-retargeter";
import type { SkeletonJointDefinition } from "./human-skeleton-hierarchy";
import { evaluateSkeletonWorldPoses } from "./human-skeleton-hierarchy";

export type MhrJointMappingEvidence = {
  sourceName: string;
  sourceVersion: string;
  sourceLocator: string;
  sourceSha256?: string;
  method: string;
  reviewedAt: string;
  reviewer: string;
  status: "unverified" | "verified";
};

export type MhrBiomechanicalJointMapping = {
  sourceJointId: string;
  targetMhrJointName: string;
  axisLocal: { x: number; y: number; z: number };
  minimumAngleRadians: number;
  maximumAngleRadians: number;
  coordinateFrame: "source_joint_local";
  /** Rotation taking source-joint local vectors into target MHR-joint local basis (XYZW). */
  sourceToTargetBasis: [number, number, number, number];
  evidence: MhrJointMappingEvidence;
  validationStatus: "pending" | "passed" | "failed";
  validationNotes?: string[];
};

export type MhrJointMappingIssue = {
  code: string;
  mappingIndex?: number;
  message: string;
};

export type MhrJointMappingAudit = {
  status: "ready" | "incomplete" | "invalid";
  sourceJointCount: number;
  targetJointCount: number;
  mappingCount: number;
  verifiedMappingCount: number;
  mappings: MhrBiomechanicalJointMapping[];
  issues: MhrJointMappingIssue[];
  execution: "not_executed";
};

const finite = (value: number): boolean => Number.isFinite(value);
const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

function isValidReviewTimestamp(value: unknown): boolean {
  if (typeof value !== "string") return false;
  const dateOnly = /^\\d{4}-\\d{2}-\\d{2}$/.test(value);
  const dateTimeWithZone = /^\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}(?:\\.\\d{1,9})?(?:Z|[+-]\\d{2}:\\d{2})$/.test(value);
  if (!dateOnly && !dateTimeWithZone) return false;
  const parsed = Date.parse(value);
  if (!Number.isFinite(parsed)) return false;
  return !dateOnly || new Date(parsed).toISOString().slice(0, 10) === value;
}

/**
 * Audit an explicitly authored biomechanical-to-MHR mapping manifest.
 * No joint correspondence, axis, limit, or coordinate basis is inferred.
 * A mapping is eligible only when its provenance is verified and its
 * independent validation status is passed.
 */
export function auditMhrBiomechanicalJointMappings(input: {
  sourceSkeleton: SkeletonJointDefinition[];
  targetMhrRig: RigSkeleton;
  mappings: MhrBiomechanicalJointMapping[];
}): MhrJointMappingAudit {
  const issues: MhrJointMappingIssue[] = [];
  const add = (code: string, message: string, mappingIndex?: number) =>
    issues.push({ code, message, ...(mappingIndex === undefined ? {} : { mappingIndex }) });

  if (!Array.isArray(input?.sourceSkeleton) || input.sourceSkeleton.length === 0) {
    add("SOURCE_SKELETON_EMPTY", "源生物力学骨架为空或无效");
  }
  if (!Array.isArray(input?.targetMhrRig?.joints) || input.targetMhrRig.joints.length !== 127) {
    add("MHR_RIG_INVALID", "目标必须是经过审核的 127 关节 MHR 原生骨架");
  }
  if (!Array.isArray(input?.mappings)) {
    add("MAPPINGS_INVALID", "映射清单必须是数组");
  }

  const sourceById = new Map<string, SkeletonJointDefinition>();
  for (const [index, joint] of (Array.isArray(input?.sourceSkeleton) ? input.sourceSkeleton : []).entries()) {
    if (!joint || typeof joint.joint_id !== "string" || !joint.joint_id.trim() || sourceById.has(joint.joint_id)) {
      add("SOURCE_JOINT_ID_INVALID", `源骨架第 ${index} 项关节标识为空或重复`);
      continue;
    }
    sourceById.set(joint.joint_id, joint);
  }

  const targetNames = new Set<string>();
  const targetParentByName = new Map<string, string | null>();
  for (const [index, joint] of (input?.targetMhrRig?.joints ?? []).entries()) {
    if (!joint || typeof joint.name !== "string" || !joint.name.trim() || targetNames.has(joint.name)) {
      add("TARGET_JOINT_INVALID", `MHR 目标骨架第 ${index} 项关节名称为空或重复`);
      continue;
    }
    targetNames.add(joint.name);
    const parentIndex = joint.parentIndex;
    if (!Number.isInteger(parentIndex) || parentIndex < -1 || parentIndex >= input.targetMhrRig.joints.length || parentIndex === index) {
      add("TARGET_PARENT_INVALID", `MHR 目标关节 ${joint.name} 的父索引无效`);
      targetParentByName.set(joint.name, "__invalid_parent__");
    } else {
      targetParentByName.set(joint.name, parentIndex === -1 ? null : input.targetMhrRig.joints[parentIndex]?.name ?? "__invalid_parent__");
    }
  }

  if (Array.isArray(input?.sourceSkeleton) && input.sourceSkeleton.length > 0) {
    try {
      evaluateSkeletonWorldPoses(input.sourceSkeleton);
    } catch (error) {
      add("SOURCE_HIERARCHY_INVALID", error instanceof Error ? error.message : "源骨架层级无效");
    }
  }

  if (Array.isArray(input?.targetMhrRig?.joints) && input.targetMhrRig.joints.length > 0) {
    const roots = input.targetMhrRig.joints.filter(joint => joint?.parentIndex === -1);
    if (roots.length !== 1) add("TARGET_ROOT_INVALID", "MHR 目标骨架必须且只能有一个根关节");
    const states = new Array(input.targetMhrRig.joints.length).fill(0);
    const visitTarget = (index: number): void => {
      if (states[index] === 1) throw new Error("MHR 目标骨架存在父子循环");
      if (states[index] === 2) return;
      states[index] = 1;
      const parent = input.targetMhrRig.joints[index]?.parentIndex;
      if (Number.isInteger(parent) && parent >= 0 && parent < states.length) visitTarget(parent);
      states[index] = 2;
    };
    try {
      input.targetMhrRig.joints.forEach((_, index) => visitTarget(index));
    } catch {
      add("TARGET_HIERARCHY_CYCLE", "MHR 目标骨架父子关系存在循环");
    }
  }

  const sourceUsed = new Set<string>();
  const targetUsed = new Set<string>();
  const mappings = Array.isArray(input?.mappings) ? input.mappings : [];
  if (mappings.length === 0) add("MAPPINGS_EMPTY", "尚未提供任何经过审核的显式映射记录");
  let verifiedMappingCount = 0;

  for (const [index, mapping] of mappings.entries()) {
    const issueCountBeforeMapping = issues.length;
    if (!isRecord(mapping)) {
      add("MAPPING_ENTRY_INVALID", "映射条目必须是对象", index);
      continue;
    }
    const sourceId = mapping.sourceJointId;
    const targetName = mapping.targetMhrJointName;
    if (typeof sourceId !== "string" || !sourceById.has(sourceId)) {
      add("SOURCE_JOINT_NOT_FOUND", "源关节不存在于指定的生物力学骨架", index);
    } else if (sourceUsed.has(sourceId)) {
      add("SOURCE_JOINT_DUPLICATED", "同一源关节不能被重复映射", index);
    } else {
      sourceUsed.add(sourceId);
    }

    if (typeof targetName !== "string" || !targetNames.has(targetName)) {
      add("TARGET_JOINT_NOT_FOUND", "目标关节不存在于审核过的 MHR 原生骨架", index);
    } else if (targetUsed.has(targetName)) {
      add("TARGET_JOINT_DUPLICATED", "同一 MHR 目标关节不能被多个执行映射占用", index);
    } else {
      targetUsed.add(targetName);
    }

    const axis = mapping.axisLocal as Record<string, unknown> | undefined;
    const axisValues = axis ? [axis.x, axis.y, axis.z] : [];
    const axisLength = axisValues.every(value => typeof value === "number" && finite(value))
      ? Math.hypot(...axisValues as number[])
      : 0;
    if (!axis || axisValues.some(value => typeof value !== "number" || !finite(value)) ||
        axisLength < 1e-8 || Math.abs(axisLength - 1) > 1e-3) {
      add("AXIS_INVALID", "局部旋转轴必须是有限且已归一化的非零向量", index);
    }
    if (typeof mapping.minimumAngleRadians !== "number" ||
        typeof mapping.maximumAngleRadians !== "number" ||
        !finite(mapping.minimumAngleRadians) || !finite(mapping.maximumAngleRadians) ||
        mapping.minimumAngleRadians >= mapping.maximumAngleRadians ||
        Math.abs(mapping.minimumAngleRadians) > Math.PI * 4 ||
        Math.abs(mapping.maximumAngleRadians) > Math.PI * 4) {
      add("ANGLE_LIMITS_INVALID", "关节角度限位必须有限、递增且处于 ±4π 弧度范围内", index);
    }
    if (mapping.coordinateFrame !== "source_joint_local") {
      add("COORDINATE_FRAME_UNSUPPORTED", "必须明确声明旋转轴位于源关节局部坐标系", index);
    }
    const basis = mapping.sourceToTargetBasis;
    if (!Array.isArray(basis) || basis.length !== 4 || !basis.every(value => typeof value === "number" && finite(value)) ||
        Math.hypot(...basis) < 1e-8 || Math.abs(Math.hypot(...basis) - 1) > 1e-3) {
      add("BASIS_TRANSFORM_INVALID", "源关节局部坐标到 MHR 目标关节局部坐标的四元数必须有限、非零且归一化", index);
    }

    if (typeof sourceId === "string" && sourceById.has(sourceId) &&
        typeof targetName === "string" && targetNames.has(targetName)) {
      const sourceParentId = sourceById.get(sourceId)!.parent_joint_id;
      const targetParentName = targetParentByName.get(targetName);
      if (sourceParentId === null) {
        if (targetParentName !== null) add("MAPPING_PARENT_MISMATCH", "源根关节必须映射到 MHR 根关节", index);
      } else {
        const parentMapping = mappings.find(candidate =>
          isRecord(candidate) && candidate.sourceJointId === sourceParentId);
        if (!parentMapping || parentMapping.targetMhrJointName !== targetParentName) {
          add("MAPPING_PARENT_MISMATCH", "映射必须保持源骨架与 MHR 骨架的直接父子关系", index);
        }
      }
    }

    const evidence = mapping.evidence as Record<string, unknown> | undefined;
    const evidenceFields = ["sourceName", "sourceVersion", "sourceLocator", "method", "reviewedAt", "reviewer"];
    const evidenceComplete = !!evidence && evidenceFields.every(key =>
      typeof evidence[key] === "string" && (evidence[key] as string).trim().length > 0);
    if (!evidenceComplete || evidence?.status !== "verified") {
      add("PROVENANCE_UNVERIFIED", "缺少完整来源、版本、定位、方法、审核时间或审核人；来源尚未标记为 verified", index);
    }
    if (evidence && !isValidReviewTimestamp(evidence.reviewedAt)) {
      add("REVIEW_TIMESTAMP_INVALID", "映射审核时间必须是有效的 ISO 日期或带时区的 ISO 日期时间", index);
    }
    if (evidence?.sourceSha256 !== undefined &&
        (typeof evidence.sourceSha256 !== "string" || !/^[a-fA-F0-9]{64}$/.test(evidence.sourceSha256))) {
      add("SOURCE_SHA256_INVALID", "来源 SHA-256 如有提供，必须是完整的 64 位十六进制摘要", index);
    }
    if (mapping.validationStatus !== "passed") {
      add("VALIDATION_NOT_PASSED", "映射必须通过独立数值/解剖验证后才能用于驱动", index);
    }
    if (issues.length === issueCountBeforeMapping &&
        evidenceComplete && evidence?.status === "verified" && mapping.validationStatus === "passed") {
      verifiedMappingCount++;
    }
  }

  const hasStructuralError = issues.some(issue =>
    ["SOURCE_SKELETON_EMPTY", "MHR_RIG_INVALID", "MAPPINGS_INVALID", "SOURCE_JOINT_ID_INVALID",
      "TARGET_JOINT_INVALID", "TARGET_PARENT_INVALID", "TARGET_ROOT_INVALID", "TARGET_HIERARCHY_CYCLE", "SOURCE_HIERARCHY_INVALID", "MAPPING_PARENT_MISMATCH", "SOURCE_JOINT_NOT_FOUND", "SOURCE_JOINT_DUPLICATED",
      "TARGET_JOINT_NOT_FOUND", "TARGET_JOINT_DUPLICATED", "AXIS_INVALID",
      "ANGLE_LIMITS_INVALID", "COORDINATE_FRAME_UNSUPPORTED", "BASIS_TRANSFORM_INVALID"].includes(issue.code));
  const status = hasStructuralError ? "invalid" : issues.length > 0 || verifiedMappingCount === 0 ? "incomplete" : "ready";

  return {
    status,
    sourceJointCount: sourceById.size,
    targetJointCount: targetNames.size,
    mappingCount: mappings.length,
    verifiedMappingCount,
    mappings: mappings as MhrBiomechanicalJointMapping[],
    issues,
    execution: "not_executed"
  };
}
