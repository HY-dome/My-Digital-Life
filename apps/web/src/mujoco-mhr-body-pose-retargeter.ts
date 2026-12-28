import * as THREE from "three";
import type { RigSkeleton } from "./rig-retargeter";
import type { MhrBodyPoseMappingAudit } from "./mhr-body-pose-mapping-audit";

export class MujocoMhrBodyPoseRetargetError extends Error {
  constructor(message: string) { super(message); this.name = "MujocoMhrBodyPoseRetargetError"; }
}
export type MujocoMhrBodyPoseRetargetResult = {
  targetCurrent: RigSkeleton; mappedBodyCount: number; unmappedSourceBodyCount: number;
  untouchedTargetJointCount: number;
  method: "explicit_local_pose_delta_with_per_mapping_basis"; execution: "executed";
};

/**
 * Applies reviewed body-pose deltas to an MHR target rig.
 * Each basis converts a source body's local rotational delta and local
 * translation displacement into the target joint's local coordinate basis.
 * No anatomy, mapping, or coordinate basis is inferred.
 */
export function retargetMujocoBodyPoseToMhrRig(input: {
  sourceRest: RigSkeleton; sourceCurrent: RigSkeleton; targetRest: RigSkeleton;
  mappingAudit: MhrBodyPoseMappingAudit;
}): MujocoMhrBodyPoseRetargetResult {
  const { sourceRest, sourceCurrent, targetRest, mappingAudit } = input ?? ({} as typeof input);
  if (!mappingAudit || mappingAudit.status !== "ready" ||
      mappingAudit.verifiedMappingCount !== mappingAudit.mappingCount || mappingAudit.issues.length !== 0) {
    throw new MujocoMhrBodyPoseRetargetError("映射审核未达到 ready，拒绝执行姿态重定向");
  }
  if (!sourceRest?.joints?.length || !sourceCurrent?.joints?.length ||
      sourceRest.joints.length !== sourceCurrent.joints.length ||
      !targetRest?.joints || targetRest.joints.length !== 127) {
    throw new MujocoMhrBodyPoseRetargetError("源参考/当前骨架必须同拓扑，目标必须是 MHR 127 关节 Rig");
  }

  const validateRig = (rig: RigSkeleton, label: string): Map<string, number> => {
    const names = new Map<string, number>(); let roots = 0;
    rig.joints.forEach((joint, index) => {
      if (!joint || typeof joint.name !== "string" || !joint.name.trim() || names.has(joint.name) ||
          !Number.isInteger(joint.parentIndex) || joint.parentIndex < -1 ||
          joint.parentIndex >= rig.joints.length || joint.parentIndex === index ||
          !Array.isArray(joint.position) || joint.position.length !== 3 || !joint.position.every(Number.isFinite) ||
          !Array.isArray(joint.quaternion) || joint.quaternion.length !== 4 ||
          !joint.quaternion.every(Number.isFinite) || Math.hypot(...joint.quaternion) < 1e-8 ||
          !Array.isArray(joint.scale) || joint.scale.length !== 3 || !joint.scale.every(Number.isFinite)) {
        throw new MujocoMhrBodyPoseRetargetError(`${label} Rig 在索引 ${index} 存在无效关节或姿态`);
      }
      names.set(joint.name, index); if (joint.parentIndex === -1) roots++;
    });
    if (roots !== 1) throw new MujocoMhrBodyPoseRetargetError(`${label} Rig 必须且只能有一个根节点`);
    const states = new Array(rig.joints.length).fill(0);
    const visit = (index: number): void => {
      if (states[index] === 1) throw new MujocoMhrBodyPoseRetargetError(`${label} Rig 层级存在循环`);
      if (states[index] === 2) return;
      states[index] = 1; const parent = rig.joints[index].parentIndex;
      if (parent >= 0) visit(parent); states[index] = 2;
    };
    rig.joints.forEach((_, index) => visit(index)); return names;
  };
  const sourceNames = validateRig(sourceRest, "源参考");
  const currentNames = validateRig(sourceCurrent, "源当前");
  const targetNames = validateRig(targetRest, "MHR 目标");
  sourceRest.joints.forEach((joint, index) => {
    const current = sourceCurrent.joints[index];
    if (current.name !== joint.name || current.parentIndex !== joint.parentIndex || !currentNames.has(joint.name)) {
      throw new MujocoMhrBodyPoseRetargetError("源当前骨架与源参考骨架的名称/父级拓扑不一致");
    }
  });

  const mappedSource = new Set<string>(); const mappedTarget = new Set<string>();
  const targetCurrent: RigSkeleton = { joints: targetRest.joints.map(joint => ({
    name: joint.name, parentIndex: joint.parentIndex,
    position: [...joint.position] as [number, number, number],
    quaternion: new THREE.Quaternion(...joint.quaternion).normalize().toArray() as [number, number, number, number],
    scale: [...joint.scale] as [number, number, number]
  })) };
  const prepared = mappingAudit.mappings.map(mapping => {
    const si = sourceNames.get(mapping.sourceBodyName); const ti = targetNames.get(mapping.targetMhrJointName);
    if (si === undefined || ti === undefined || mappedSource.has(mapping.sourceBodyName) || mappedTarget.has(mapping.targetMhrJointName)) {
      throw new MujocoMhrBodyPoseRetargetError("映射源/目标关节缺失或不是一对一映射");
    }
    mappedSource.add(mapping.sourceBodyName); mappedTarget.add(mapping.targetMhrJointName);
    const sourceParentIndex = sourceRest.joints[si].parentIndex;
    const targetParentIndex = targetRest.joints[ti].parentIndex;
    const actualSourceParent = sourceParentIndex === -1 ? null : sourceRest.joints[sourceParentIndex].name;
    const actualTargetParent = targetParentIndex === -1 ? null : targetRest.joints[targetParentIndex].name;
    if (mapping.sourceParentBodyName !== actualSourceParent || mapping.targetParentMhrJointName !== actualTargetParent) {
      throw new MujocoMhrBodyPoseRetargetError(`映射父级与实际 Rig 不一致：${mapping.sourceBodyName}`);
    }
    if (actualSourceParent !== null) {
      const parentIndex = sourceParentIndex;
      const sourceParentIsRoot = sourceRest.joints[parentIndex].parentIndex === -1;
      const targetParentIsRoot = targetParentIndex >= 0 && targetRest.joints[targetParentIndex].parentIndex === -1;
      if (sourceParentIsRoot) {
        if (!targetParentIsRoot) throw new MujocoMhrBodyPoseRetargetError(`源根父级必须对应 MHR 根节点：${mapping.sourceBodyName}`);
      } else {
        const parentMapping = mappingAudit.mappings.find(item => item.sourceBodyName === actualSourceParent);
        if (!parentMapping || parentMapping.targetMhrJointName !== actualTargetParent) {
          throw new MujocoMhrBodyPoseRetargetError(`映射父子关系不闭合：${mapping.sourceBodyName}`);
        }
      }
    } else if (actualTargetParent !== null) {
      throw new MujocoMhrBodyPoseRetargetError("源根映射必须对应目标根");
    }
    return { mapping, si, ti };
  });

  for (const { mapping, si, ti } of prepared) {
    const sourceRestJoint = sourceRest.joints[si]; const sourceCurrentJoint = sourceCurrent.joints[si];
    const targetRestJoint = targetRest.joints[ti];
    const jointBasis = new THREE.Quaternion(...mapping.sourceJointToTargetJointBasis).normalize();
    const inverseJointBasis = jointBasis.clone().invert();
    const delta = new THREE.Quaternion(...sourceRestJoint.quaternion).normalize().invert()
      .multiply(new THREE.Quaternion(...sourceCurrentJoint.quaternion).normalize()).normalize();
    const targetDelta = jointBasis.clone().multiply(delta).multiply(inverseJointBasis).normalize();
    const targetRotation = new THREE.Quaternion(...targetRestJoint.quaternion).normalize()
      .multiply(targetDelta).normalize();
    targetCurrent.joints[ti].quaternion = targetRotation.toArray() as [number, number, number, number];
    if (mapping.allowTranslation) {
      const parentBasis = new THREE.Quaternion(...mapping.sourceParentToTargetParentBasis).normalize();
      const displacement = new THREE.Vector3(...sourceCurrentJoint.position)
        .sub(new THREE.Vector3(...sourceRestJoint.position)).applyQuaternion(parentBasis)
        .multiplyScalar(mapping.translationScale);
      targetCurrent.joints[ti].position = new THREE.Vector3(...targetRestJoint.position)
        .add(displacement).toArray() as [number, number, number];
    }
  }
  return {
    targetCurrent, mappedBodyCount: prepared.length,
    unmappedSourceBodyCount: mappingAudit.explicitlyUnmappedBodyCount,
    untouchedTargetJointCount: targetRest.joints.length - mappedTarget.size,
    method: "explicit_local_pose_delta_with_per_mapping_basis", execution: "executed"
  };
}
