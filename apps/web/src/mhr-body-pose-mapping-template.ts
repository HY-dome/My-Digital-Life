import type { RigSkeleton } from "./rig-retargeter";
import type { MhrBodyPoseSourceBody } from "./mhr-body-pose-mapping-audit";

export type MhrBodyPoseMappingTemplate = {
  schema_version: 1;
  source_model: {
    name: string;
    version: string;
    model_file: string;
    commit: string;
    sha256: string | null;
  };
  source_reference_pose: "first_exported_keyframe_requires_review";
  target_rig: { joint_count: 127; joints: Array<{
    index: number; name: string; parent_index: number; parent_name: string | null;
    position: [number, number, number];
    quaternion: [number, number, number, number];
    scale: [number, number, number];
  }> };
  source_body_inventory: Array<MhrBodyPoseSourceBody & {
    disposition: "pending_manual_review";
    review_reason: string;
  }>;
  mappings: [];
  rules: string[];
};

/**
 * Creates a complete, deliberately unassigned mapping worksheet from an exact
 * source body inventory and an actual MHR 127-joint rest rig. It never guesses
 * anatomy, target joints, coordinate bases, or translation policies.
 */
export function createMhrBodyPoseMappingTemplate(input: {
  sourceModel: {
    name: string; version: string; modelFile: string; commit: string; sha256?: string | null;
  };
  sourceBodies: MhrBodyPoseSourceBody[];
  targetMhrRestRig: RigSkeleton;
}): MhrBodyPoseMappingTemplate {
  if (!input || !input.sourceModel ||
      ![input.sourceModel.name, input.sourceModel.version, input.sourceModel.modelFile, input.sourceModel.commit]
        .every(value => typeof value === "string" && value.trim().length > 0) ||
      !(input.sourceModel.sha256 == null ||
        (typeof input.sourceModel.sha256 === "string" && /^[a-f0-9]{64}$/i.test(input.sourceModel.sha256)))) {
    throw new Error("映射模板必须记录完整、固定的源模型名称、版本、文件和提交标识");
  }
  if (!Array.isArray(input.sourceBodies) || input.sourceBodies.length < 2) {
    throw new Error("映射模板必须包含完整源 body 清单（包括 world）");
  }
  const target = input.targetMhrRestRig;
  if (!target || !Array.isArray(target.joints) || target.joints.length !== 127) {
    throw new Error("映射模板必须使用真实 MHR 127 关节静息 Rig");
  }
  const sourceNames = new Set<string>();
  let roots = 0;
  const sourceBodyInventory = input.sourceBodies.map((body, index) => {
    if (!body || typeof body.bodyName !== "string" || !body.bodyName.trim() || sourceNames.has(body.bodyName) ||
        !Array.isArray(body.jointNames) || body.jointNames.some(name => typeof name !== "string" || !name.trim()) ||
        !Array.isArray(body.restLocalPositionM) || body.restLocalPositionM.length !== 3 ||
        !body.restLocalPositionM.every(Number.isFinite) ||
        !Array.isArray(body.restLocalQuaternion) || body.restLocalQuaternion.length !== 4 ||
        !body.restLocalQuaternion.every(Number.isFinite) ||
        Math.abs(Math.hypot(...body.restLocalQuaternion) - 1) > 1e-3) {
      throw new Error(`源 body 清单第 ${index} 项无效或重复`);
    }
    sourceNames.add(body.bodyName);
    if (body.parentBodyName === null) roots++;
    return {
      bodyName: body.bodyName,
      parentBodyName: body.parentBodyName,
      jointNames: [...body.jointNames],
      restLocalPositionM: [...body.restLocalPositionM] as [number, number, number],
      restLocalQuaternion: [...body.restLocalQuaternion] as [number, number, number, number],
      disposition: "pending_manual_review" as const,
      review_reason: body.bodyName === "world"
        ? "源模型根节点；不作为人体骨骼映射目标。"
        : "待人工核对解剖语义、层级、局部坐标系和 MHR 目标；当前禁止自动映射。"
    };
  });
  if (roots !== 1) throw new Error("源 body 清单必须且只能包含一个根节点");
  for (const body of sourceBodyInventory) {
    if (body.parentBodyName !== null && !sourceNames.has(body.parentBodyName)) {
      throw new Error(`源 body ${body.bodyName} 的父级 ${body.parentBodyName} 不在清单中`);
    }
  }
  const targetNames = new Set<string>();
  let targetRoots = 0;
  const targetJoints = target.joints.map((joint, index) => {
    if (!joint || typeof joint.name !== "string" || !joint.name.trim() || targetNames.has(joint.name) ||
        !Number.isInteger(joint.parentIndex) || joint.parentIndex < -1 ||
        joint.parentIndex >= 127 || joint.parentIndex === index ||
        !Array.isArray(joint.position) || joint.position.length !== 3 || !joint.position.every(Number.isFinite) ||
        !Array.isArray(joint.quaternion) || joint.quaternion.length !== 4 ||
        !joint.quaternion.every(Number.isFinite) ||
        Math.abs(Math.hypot(...joint.quaternion) - 1) > 1e-3 ||
        !Array.isArray(joint.scale) || joint.scale.length !== 3 ||
        !joint.scale.every(value => Number.isFinite(value) && value > 0)) {
      throw new Error(`MHR 目标 Rig 第 ${index} 项无效或重复`);
    }
    targetNames.add(joint.name);
    if (joint.parentIndex === -1) targetRoots++;
    return {
      index, name: joint.name, parent_index: joint.parentIndex,
      parent_name: joint.parentIndex === -1 ? null : target.joints[joint.parentIndex]?.name ?? null,
      position: [...joint.position] as [number, number, number],
      quaternion: [...joint.quaternion] as [number, number, number, number],
      scale: [...joint.scale] as [number, number, number]
    };
  });
  if (targetRoots !== 1) throw new Error("MHR 目标 Rig 必须且只能有一个根节点");
  return {
    schema_version: 1,
    source_model: {
      name: input.sourceModel.name,
      version: input.sourceModel.version,
      model_file: input.sourceModel.modelFile,
      commit: input.sourceModel.commit,
      sha256: input.sourceModel.sha256 ?? null
    },
    source_reference_pose: "first_exported_keyframe_requires_review",
    target_rig: { joint_count: 127, joints: targetJoints },
    source_body_inventory: sourceBodyInventory,
    mappings: [],
    rules: [
      "模板生成不代表解剖映射完成。",
      "不得按数组索引、名称相似或骨骼位置近似自动建立映射。",
      "每个非 world 源 body 必须经人工审核后映射，或记录明确未映射原因。",
      "旋转坐标基与平移坐标基必须分别校准、分别记录。",
      "审核证据必须绑定源模型版本、源参考 keyframe 和目标 MHR 静息 Rig 的哈希。",
      "未完成独立姿态验证的映射不得标记为 ready。"
    ]
  };
}
