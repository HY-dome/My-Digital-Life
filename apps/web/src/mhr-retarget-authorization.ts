import { parseMhrBodyPoseMappingReviewDocumentJson } from "./mhr-body-pose-mapping-review-document";
import type { RigSkeleton } from "./rig-retargeter";

export const MHR_RETARGET_ACTIONS = ["IDLE", "WALK", "TURN", "SIT", "STAND", "WAVE", "LOOK"] as const;
export type MhrRetargetAction = typeof MHR_RETARGET_ACTIONS[number];
export type MhrRetargetAuthorizationStatus = "mapping_ready" | "action_ready" | "approved";

export type MhrRetargetApprovalAttestation = {
  reviewerRecordId: string;
  signature: string;
};

export type MhrRetargetAuthorization = {
  schemaVersion: 1;
  status: MhrRetargetAuthorizationStatus;
  action: MhrRetargetAction;
  sourceModelSha256: string;
  sourceReferencePoseSha256: string;
  targetRigSha256: string;
  mappingDocumentSha256: string;
  requiredTargetJointNames: string[];
  mappedTargetJointNames: string[];
  reviewerAttestation?: MhrRetargetApprovalAttestation;
};

export type MhrRetargetAuthorizationInput = {
  action: MhrRetargetAction;
  sourceModelBytes: Uint8Array;
  sourceReferencePoseBytes: Uint8Array;
  mappingDocumentSha256: string;
  targetRestRig: RigSkeleton;
  mappingReviewDocumentJson: string;
  requiredTargetJointNames: string[];
  reviewerAttestation?: MhrRetargetApprovalAttestation;
};

export type MhrRetargetAuthorizationResult = {
  authorization: MhrRetargetAuthorization;
  missingRequiredTargetJointNames: string[];
};

const SHA256 = /^[a-f0-9]{64}$/i;
const nonEmpty = (value: unknown): value is string =>
  typeof value === "string" && value.trim().length > 0;

function stableRigPayload(rig: RigSkeleton): string {
  if (!rig || !Array.isArray(rig.joints) || rig.joints.length !== 127) {
    throw new Error("目标 MHR Rig 必须包含恰好 127 个关节");
  }
  const names = new Set<string>();
  const joints = rig.joints.map((joint, index) => {
    if (!joint || !nonEmpty(joint.name) || names.has(joint.name) ||
        !Number.isInteger(joint.parentIndex) || joint.parentIndex < -1 ||
        joint.parentIndex >= rig.joints.length || joint.parentIndex === index ||
        !Array.isArray(joint.position) || joint.position.length !== 3 || !joint.position.every(Number.isFinite) ||
        !Array.isArray(joint.quaternion) || joint.quaternion.length !== 4 ||
        !joint.quaternion.every(Number.isFinite) || Math.hypot(...joint.quaternion) < 1e-8 ||
        !Array.isArray(joint.scale) || joint.scale.length !== 3 ||
        !joint.scale.every(value => Number.isFinite(value) && value > 0)) {
      throw new Error(`目标 MHR Rig 第 ${index} 个关节无效或重复`);
    }
    names.add(joint.name);
    return {
      index,
      name: joint.name,
      parentIndex: joint.parentIndex,
      position: joint.position,
      quaternion: joint.quaternion,
      scale: joint.scale
    };
  });
  let roots = 0;
  joints.forEach(joint => { if (joint.parentIndex === -1) roots++; });
  if (roots !== 1) throw new Error("目标 MHR Rig 必须且只能有一个根节点");
  const state = new Array(joints.length).fill(0);
  const visit = (index: number): void => {
    if (state[index] === 1) throw new Error("目标 MHR Rig 父子层级存在循环");
    if (state[index] === 2) return;
    state[index] = 1;
    const parent = joints[index].parentIndex;
    if (parent >= 0) visit(parent);
    state[index] = 2;
  };
  joints.forEach((_, index) => visit(index));
  return JSON.stringify({ schemaVersion: 1, joints });
}

export async function sha256Bytes(value: Uint8Array): Promise<string> {
  if (!globalThis.crypto?.subtle) throw new Error("当前环境不支持 Web Crypto SHA-256");
  const bytes = new Uint8Array(value);
  const digest = await globalThis.crypto.subtle.digest("SHA-256", bytes);

  return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, "0")).join("");
}

export async function sha256Utf8(value: string): Promise<string> {
  return sha256Bytes(new TextEncoder().encode(value));
}

export async function fingerprintMhrTargetRigSha256(rig: RigSkeleton): Promise<string> {
  return sha256Utf8(stableRigPayload(rig));
}

/**
 * Builds a staged authorization record. "approved" is emitted only when the
 * caller supplies a signed reviewer attestation; verification of that signature
 * remains a mandatory runtime step and is deliberately not inferred here.
 */
export async function createMhrRetargetAuthorization(
  input: MhrRetargetAuthorizationInput
): Promise<MhrRetargetAuthorizationResult> {
  if (!input || !MHR_RETARGET_ACTIONS.includes(input.action)) {
    throw new Error("不支持的 MHR 动作类型");
  }
  for (const [label, value] of [["映射审核文件", input.mappingDocumentSha256]] as const) {
    if (typeof value !== "string" || !SHA256.test(value)) {
      throw new Error(`${label}必须提供有效 SHA-256`);
    }
  }
  if (typeof input.mappingReviewDocumentJson !== "string" || !input.mappingReviewDocumentJson.trim()) {
    throw new Error("必须提供原始映射审核 JSON，不能直接信任调用方传入的 audit 对象");
  }
  if (!(input.sourceModelBytes instanceof Uint8Array) || input.sourceModelBytes.byteLength === 0 ||
      !(input.sourceReferencePoseBytes instanceof Uint8Array) || input.sourceReferencePoseBytes.byteLength === 0) {
    throw new Error("必须提供源模型与源参考姿态的原始字节，不能信任外部传入的 SHA-256 字符串");
  }
  const sourceModelSha256 = await sha256Bytes(input.sourceModelBytes);
  const sourceReferencePoseSha256 = await sha256Bytes(input.sourceReferencePoseBytes);
  const parsedReview = parseMhrBodyPoseMappingReviewDocumentJson(input.mappingReviewDocumentJson);
  const mappingDocumentDigest = await sha256Utf8(input.mappingReviewDocumentJson);
  if (mappingDocumentDigest !== input.mappingDocumentSha256.toLowerCase()) {
    throw new Error("映射审核文件 SHA-256 与原始 JSON 内容不匹配");
  }
  if (parsedReview.audit.status !== "ready" ||
      parsedReview.audit.verifiedMappingCount !== parsedReview.audit.mappingCount ||
      parsedReview.audit.issues.length !== 0 || parsedReview.audit.execution !== "not_executed") {
    throw new Error("从原始映射审核 JSON 重新计算的结构审核未达到 ready，不能建立动作授权");
  }
  const declaredSourceHash = parsedReview.document.source_model.sha256;
  if (!declaredSourceHash || declaredSourceHash.toLowerCase() !== sourceModelSha256) {
    throw new Error("映射审核文件必须声明与源模型原始字节一致的 SHA-256");
  }
  const referencePoseDetails = parsedReview.document.source_reference_pose_details;
  if (!referencePoseDetails || typeof referencePoseDetails.sha256 !== "string" ||
      referencePoseDetails.sha256.toLowerCase() !== sourceReferencePoseSha256) {
    throw new Error("映射审核文件必须声明与源参考姿态原始字节一致的 SHA-256");
  }
  if (!Array.isArray(input.requiredTargetJointNames) || input.requiredTargetJointNames.length === 0 ||
      input.requiredTargetJointNames.some(name => !nonEmpty(name)) ||
      new Set(input.requiredTargetJointNames).size !== input.requiredTargetJointNames.length) {
    throw new Error("动作必须提供非空、无重复的审核关节需求清单");
  }
  const reviewedTargetRig: RigSkeleton = {
    joints: parsedReview.document.target_rig.joints.map(joint => ({
      name: joint.name,
      parentIndex: joint.parent_index,
      position: [...joint.position] as [number, number, number],
      quaternion: [...joint.quaternion] as [number, number, number, number],
      scale: [...joint.scale] as [number, number, number]
    }))
  };
  const targetRigSha256 = await fingerprintMhrTargetRigSha256(input.targetRestRig);
  const reviewedTargetRigSha256 = await fingerprintMhrTargetRigSha256(reviewedTargetRig);
  if (targetRigSha256 !== reviewedTargetRigSha256) {
    throw new Error("审核文档中的目标 Rig 与实际授权目标 Rig 不一致");
  }
  const mappedTargetJointNames = [...new Set(parsedReview.audit.mappings.map(item => item.targetMhrJointName))].sort();
  const mapped = new Set(mappedTargetJointNames);
  const missingRequiredTargetJointNames = input.requiredTargetJointNames
    .filter(name => !mapped.has(name)).sort();
  const actionReady = missingRequiredTargetJointNames.length === 0;
  const attestation = input.reviewerAttestation;
  if (attestation && (!nonEmpty(attestation.reviewerRecordId) || !nonEmpty(attestation.signature))) {
    throw new Error("审核授权凭证必须包含审核记录 ID 和签名");
  }
  const status: MhrRetargetAuthorizationStatus =
    !actionReady ? "mapping_ready" : attestation ? "approved" : "action_ready";
  return {
    authorization: {
      schemaVersion: 1,
      status,
      action: input.action,
      sourceModelSha256,
      sourceReferencePoseSha256,
      targetRigSha256,
      mappingDocumentSha256: input.mappingDocumentSha256.toLowerCase(),
      requiredTargetJointNames: [...input.requiredTargetJointNames].sort(),
      mappedTargetJointNames,
      ...(attestation ? { reviewerAttestation: { ...attestation } } : {})
    },
    missingRequiredTargetJointNames
  };
}

export async function validateMhrRetargetAuthorization(
  authorization: MhrRetargetAuthorization,
  current: {
    action: MhrRetargetAction;
    sourceModelBytes: Uint8Array;
    sourceReferencePoseBytes: Uint8Array;
    mappingDocumentSha256: string;
    mappingReviewDocumentJson: string;
    targetRestRig: RigSkeleton;
    requiredTargetJointNames: string[];
  },
  verifyReviewerAttestation: (input: {
    reviewerRecordId: string;
    signature: string;
    authorization: Omit<MhrRetargetAuthorization, "reviewerAttestation">;
  }) => Promise<boolean>
): Promise<void> {
  if (!authorization || authorization.schemaVersion !== 1 || authorization.status !== "approved" ||
      !authorization.reviewerAttestation || !nonEmpty(authorization.reviewerAttestation.reviewerRecordId) ||
      !nonEmpty(authorization.reviewerAttestation.signature)) {
    throw new Error("只有具有审核签名的 approved 授权才能执行");
  }
  const validJointList = (names: unknown): names is string[] =>
    Array.isArray(names) && names.length > 0 &&
    names.every(nonEmpty) && new Set(names).size === names.length;
  if (!validJointList(authorization.requiredTargetJointNames) ||
      !validJointList(authorization.mappedTargetJointNames) ||
      !validJointList(current.requiredTargetJointNames) ||
      current.requiredTargetJointNames.some(name => !authorization.mappedTargetJointNames.includes(name))) {
    throw new Error("授权或当前动作的关节需求清单无效，或授权映射未覆盖全部必需关节");
  }
  if (!SHA256.test(current.mappingDocumentSha256) ||
      typeof current.mappingReviewDocumentJson !== "string" || !current.mappingReviewDocumentJson.trim()) {
    throw new Error("执行前必须提供有效的映射审核文件 SHA-256 和原始 JSON");
  }
  const currentReview = parseMhrBodyPoseMappingReviewDocumentJson(current.mappingReviewDocumentJson);
  const currentMappingDocumentSha256 = await sha256Utf8(current.mappingReviewDocumentJson);
  if (currentMappingDocumentSha256 !== current.mappingDocumentSha256.toLowerCase() ||
      currentReview.audit.status !== "ready" ||
      currentReview.audit.verifiedMappingCount !== currentReview.audit.mappingCount ||
      currentReview.audit.issues.length !== 0 || currentReview.audit.execution !== "not_executed") {
    throw new Error("执行时映射审核文件哈希或重新计算的审核状态不合格");
  }
  const currentMappedNames = [...new Set(currentReview.audit.mappings.map(item => item.targetMhrJointName))].sort();
  if (JSON.stringify(currentMappedNames) !== JSON.stringify([...authorization.mappedTargetJointNames].sort())) {
    throw new Error("执行时映射审核文件与授权记录中的关节映射不一致");
  }
  if (!(current.sourceModelBytes instanceof Uint8Array) || current.sourceModelBytes.byteLength === 0 ||
      !(current.sourceReferencePoseBytes instanceof Uint8Array) || current.sourceReferencePoseBytes.byteLength === 0) {
    throw new Error("执行前必须提供当前源模型与参考姿态原始字节");
  }
  const currentSourceModelSha256 = await sha256Bytes(current.sourceModelBytes);
  const currentSourceReferencePoseSha256 = await sha256Bytes(current.sourceReferencePoseBytes);
  const currentRigSha256 = await fingerprintMhrTargetRigSha256(current.targetRestRig);
  const exactMatch =
    authorization.action === current.action &&
    authorization.sourceModelSha256 === currentSourceModelSha256 &&
    authorization.sourceReferencePoseSha256 === currentSourceReferencePoseSha256 &&
    authorization.mappingDocumentSha256 === currentMappingDocumentSha256 &&
    authorization.targetRigSha256 === currentRigSha256 &&
    JSON.stringify([...authorization.requiredTargetJointNames].sort()) ===
      JSON.stringify([...current.requiredTargetJointNames].sort());
  if (!exactMatch) throw new Error("授权与当前动作、源资产、参考姿态、映射文件或目标 Rig 不匹配");
  const { reviewerAttestation, ...signedAuthorization } = authorization;
  const verified = await verifyReviewerAttestation({
    reviewerRecordId: reviewerAttestation.reviewerRecordId,
    signature: reviewerAttestation.signature,
    authorization: signedAuthorization
  });
  if (verified !== true) throw new Error("审核签名验证失败，拒绝执行姿态重定向");
}
