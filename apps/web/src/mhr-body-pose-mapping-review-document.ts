import type { RigSkeleton } from "./rig-retargeter";
import {
  auditMhrBodyPoseMappings,
  type ExplicitlyUnmappedSourceBody,
  type MhrBodyPoseMapping,
  type MhrBodyPoseMappingAudit,
  type MhrBodyPoseSourceBody
} from "./mhr-body-pose-mapping-audit";
import type { MhrBodyPoseMappingTemplate } from "./mhr-body-pose-mapping-template";

export type MhrBodyPoseMappingReviewDocument = {
  schema_version: 1;
  source_model: MhrBodyPoseMappingTemplate["source_model"];
  source_reference_pose: MhrBodyPoseMappingTemplate["source_reference_pose"];
  source_reference_pose_details?: Record<string, unknown>;
  target_rig: MhrBodyPoseMappingTemplate["target_rig"];
  source_body_inventory: MhrBodyPoseMappingTemplate["source_body_inventory"];
  mappings: MhrBodyPoseMapping[];
  explicitly_unmapped_bodies: ExplicitlyUnmappedSourceBody[];
  provenance?: Record<string, unknown>;
};

export type MhrBodyPoseMappingReviewValidation = {
  document: MhrBodyPoseMappingReviewDocument;
  audit: MhrBodyPoseMappingAudit;
};

export class MhrBodyPoseMappingReviewDocumentError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "MhrBodyPoseMappingReviewDocumentError";
  }
}

const objectValue = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const nonEmpty = (value: unknown): value is string =>
  typeof value === "string" && value.trim().length > 0;
const finiteTuple = (value: unknown, length: number): value is number[] =>
  Array.isArray(value) && value.length === length &&
  value.every(item => typeof item === "number" && Number.isFinite(item));

/** Turns a generated blank worksheet into an editable, versioned review document. */
export function createMhrBodyPoseMappingReviewDocument(
  template: MhrBodyPoseMappingTemplate,
  provenance?: Record<string, unknown>
): MhrBodyPoseMappingReviewDocument {
  if (!template || template.schema_version !== 1 || template.target_rig?.joint_count !== 127) {
    throw new MhrBodyPoseMappingReviewDocumentError("输入必须是 schema_version=1 的 MHR 127 关节映射模板");
  }
  return {
    schema_version: 1,
    source_model: { ...template.source_model },
    source_reference_pose: template.source_reference_pose,
    target_rig: {
      joint_count: 127,
      joints: template.target_rig.joints.map(joint => ({ ...joint }))
    },
    source_body_inventory: template.source_body_inventory.map(body => ({
      ...body,
      jointNames: [...body.jointNames],
      restLocalPositionM: [...body.restLocalPositionM],
      restLocalQuaternion: [...body.restLocalQuaternion]
    })),
    mappings: [],
    explicitly_unmapped_bodies: [],
    ...(provenance ? { provenance: { ...provenance } } : {})
  };
}

/**
 * Parses a user-edited review JSON document. Structural and hierarchy failures
 * are rejected; an incomplete audit is returned so reviewers can fill it in.
 */
export function validateMhrBodyPoseMappingReviewDocument(
  value: unknown
): MhrBodyPoseMappingReviewValidation {
  if (!objectValue(value) || value.schema_version !== 1) {
    throw new MhrBodyPoseMappingReviewDocumentError("映射审核文件必须是 schema_version=1 的 JSON 对象");
  }
  const model = value.source_model;
  if (!objectValue(model) ||
      ![model.name, model.version, model.model_file].every(nonEmpty) ||
      typeof model.commit !== "string" || !/^[a-f0-9]{40}$/i.test(model.commit) ||
      !(model.sha256 === null || model.sha256 === undefined ||
        (typeof model.sha256 === "string" && /^[a-f0-9]{64}$/i.test(model.sha256)))) {
    throw new MhrBodyPoseMappingReviewDocumentError("源模型身份字段缺失或 SHA-256 格式无效");
  }
  if (value.source_reference_pose !== "first_exported_keyframe_requires_review") {
    throw new MhrBodyPoseMappingReviewDocumentError("源参考姿态类型不受支持或缺失");
  }
  const target = value.target_rig;
  if (!objectValue(target) || target.joint_count !== 127 || !Array.isArray(target.joints) ||
      target.joints.length !== 127) {
    throw new MhrBodyPoseMappingReviewDocumentError("目标 Rig 必须包含恰好 127 个关节");
  }
  const targetJointEntries = target.joints;
  const targetJoints = targetJointEntries.map((joint, index) => {
    if (!objectValue(joint) || joint.index !== index || !nonEmpty(joint.name) ||
        !Number.isInteger(joint.parent_index) ||
        (joint.parent_index as number) < -1 || (joint.parent_index as number) >= 127 ||
        !finiteTuple(joint.position, 3) || !finiteTuple(joint.quaternion, 4) ||
        !finiteTuple(joint.scale, 3)) {
      throw new MhrBodyPoseMappingReviewDocumentError(`目标 Rig 第 ${index} 项无效`);
    }
    const expectedParentName = joint.parent_index === -1
      ? null
      : (targetJointEntries[joint.parent_index as number] as Record<string, unknown> | undefined)?.name;
    if (joint.parent_name !== expectedParentName) {
      throw new MhrBodyPoseMappingReviewDocumentError(`目标 Rig 第 ${index} 项 parent_name 与 parent_index 不一致`);
    }
    return {
      name: joint.name,
      parentIndex: joint.parent_index as number,
      position: [...joint.position] as [number, number, number],
      quaternion: [...joint.quaternion] as [number, number, number, number],
      scale: [...joint.scale] as [number, number, number]
    };
  });
  const inventory = value.source_body_inventory;
  if (!Array.isArray(inventory) || inventory.length < 2) {
    throw new MhrBodyPoseMappingReviewDocumentError("源 body 清单必须包含 world 和至少一个 body");
  }
  const sourceBodies: MhrBodyPoseSourceBody[] = inventory.map((body, index) => {
    if (!objectValue(body) || !nonEmpty(body.bodyName) ||
        !(body.parentBodyName === null || nonEmpty(body.parentBodyName)) ||
        !Array.isArray(body.jointNames) || body.jointNames.some(name => !nonEmpty(name)) ||
        !finiteTuple(body.restLocalPositionM, 3) || !finiteTuple(body.restLocalQuaternion, 4) ||
        body.disposition !== "pending_manual_review" || !nonEmpty(body.review_reason)) {
      throw new MhrBodyPoseMappingReviewDocumentError(`源 body 清单第 ${index} 项无效`);
    }
    return {
      bodyName: body.bodyName,
      parentBodyName: body.parentBodyName as string | null,
      jointNames: [...body.jointNames] as string[],
      restLocalPositionM: [...body.restLocalPositionM] as [number, number, number],
      restLocalQuaternion: [...body.restLocalQuaternion] as [number, number, number, number]
    };
  });
  if (!Array.isArray(value.mappings)) {
    throw new MhrBodyPoseMappingReviewDocumentError("mappings 必须是数组");
  }
  const mappings: MhrBodyPoseMapping[] = value.mappings.map((mapping, index) => {
    const evidence = objectValue(mapping) && objectValue(mapping.evidence) ? mapping.evidence : null;
    if (!objectValue(mapping) ||
        !nonEmpty(mapping.sourceBodyName) || !nonEmpty(mapping.sourceParentBodyName) ||
        !nonEmpty(mapping.targetMhrJointName) ||
        !(mapping.targetParentMhrJointName === null || nonEmpty(mapping.targetParentMhrJointName)) ||
        !finiteTuple(mapping.sourceParentToTargetParentBasis, 4) ||
        !finiteTuple(mapping.sourceJointToTargetJointBasis, 4) ||
        !Number.isFinite(mapping.translationScale) || (mapping.translationScale as number) < 0 ||
        typeof mapping.allowTranslation !== "boolean" ||
        !evidence ||
        !["sourceName", "sourceVersion", "sourceLocator", "method", "reviewedAt", "reviewer"]
          .every(key => nonEmpty(evidence[key])) ||
        !["verified", "unverified"].includes(String(evidence.status)) ||
        !["pending", "passed", "failed"].includes(String(mapping.validationStatus)) ||
        (mapping.validationNotes !== undefined &&
          (!Array.isArray(mapping.validationNotes) || mapping.validationNotes.some(note => !nonEmpty(note))))) {
      throw new MhrBodyPoseMappingReviewDocumentError(`映射记录第 ${index} 项字段无效`);
    }
    if (Math.abs(Math.hypot(...(mapping.sourceParentToTargetParentBasis as number[])) - 1) > 1e-3 ||
        Math.abs(Math.hypot(...(mapping.sourceJointToTargetJointBasis as number[])) - 1) > 1e-3) {
      throw new MhrBodyPoseMappingReviewDocumentError(`映射记录第 ${index} 项坐标基四元数未归一化`);
    }
    return mapping as unknown as MhrBodyPoseMapping;
  });
  if (!Array.isArray(value.explicitly_unmapped_bodies)) {
    throw new MhrBodyPoseMappingReviewDocumentError("explicitly_unmapped_bodies 必须是数组");
  }
  const unmappedBodies: ExplicitlyUnmappedSourceBody[] = value.explicitly_unmapped_bodies.map((item, index) => {
    if (!objectValue(item) || !nonEmpty(item.sourceBodyName) || !nonEmpty(item.reason)) {
      throw new MhrBodyPoseMappingReviewDocumentError(`明确未映射记录第 ${index} 项无效`);
    }
    return { sourceBodyName: item.sourceBodyName, reason: item.reason };
  });
  const audit = auditMhrBodyPoseMappings({
    sourceBodies,
    targetMhrRestRig: { joints: targetJoints },
    mappings,
    unmappedBodies
  });
  if (audit.status === "invalid") {
    throw new MhrBodyPoseMappingReviewDocumentError(
      `映射审核文件结构或层级无效：${audit.issues.map(issue => issue.code).join(", ")}`
    );
  }
  const document: MhrBodyPoseMappingReviewDocument = {
    schema_version: 1,
    source_model: {
      name: model.name as string,
      version: model.version as string,
      model_file: model.model_file as string,
      commit: model.commit as string,
      sha256: (model.sha256 as string | null | undefined) ?? null
    },
    source_reference_pose: "first_exported_keyframe_requires_review",
    ...(objectValue(value.source_reference_pose_details)
      ? { source_reference_pose_details: value.source_reference_pose_details } : {}),
    target_rig: target as unknown as MhrBodyPoseMappingReviewDocument["target_rig"],
    source_body_inventory: inventory as unknown as MhrBodyPoseMappingReviewDocument["source_body_inventory"],
    mappings,
    explicitly_unmapped_bodies: unmappedBodies,
    ...(objectValue(value.provenance) ? { provenance: value.provenance } : {})
  };
  return { document, audit };
}

export function parseMhrBodyPoseMappingReviewDocumentJson(
  json: string
): MhrBodyPoseMappingReviewValidation {
  if (typeof json !== "string") {
    throw new MhrBodyPoseMappingReviewDocumentError("映射审核文件内容必须是 JSON 文本");
  }
  let value: unknown;
  try {
    value = JSON.parse(json) as unknown;
  } catch {
    throw new MhrBodyPoseMappingReviewDocumentError("映射审核文件不是有效 JSON");
  }
  return validateMhrBodyPoseMappingReviewDocument(value);
}
