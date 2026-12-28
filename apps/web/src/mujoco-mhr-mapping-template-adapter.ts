import type { RigSkeleton } from "./rig-retargeter";
import type { MhrBodyPoseMappingTemplate } from "./mhr-body-pose-mapping-template";
import { createMhrBodyPoseMappingTemplate } from "./mhr-body-pose-mapping-template";
import {
  mujocoTrajectoryFramesToRigFrames,
  type MujocoExportedTrajectoryFrame
} from "./mujoco-trajectory-rig-adapter";

export type MujocoExportedBodyLayout = {
  index: number;
  name: string;
  parent_index: number;
  parent_name: string | null;
  joint_names: string[];
};

/**
 * Builds the human-review worksheet directly from the actual MuJoCo exporter
 * payload and MHR neutral rig. The body layout and first frame must agree
 * exactly; no anatomical correspondence is inferred.
 */
export function createMujocoMhrMappingTemplateFromExport(input: {
  sourceModel: {
    name: string; version: string; modelFile: string; commit: string; sha256?: string | null;
  };
  bodyLayout: MujocoExportedBodyLayout[];
  frames: MujocoExportedTrajectoryFrame[];
  targetMhrRestRig: RigSkeleton;
}): {
  template: MhrBodyPoseMappingTemplate;
  sourceFrameCount: number;
  sourceBodyCount: number;
  targetJointCount: 127;
} {
  if (!input || !Array.isArray(input.bodyLayout) || input.bodyLayout.length === 0) {
    throw new Error("MuJoCo→MHR 映射模板必须包含模型级 body_layout");
  }
  const converted = mujocoTrajectoryFramesToRigFrames(input.frames);
  if (input.bodyLayout.length !== converted.sourceRest.joints.length) {
    throw new Error("MuJoCo body_layout 与轨迹帧 body 数量不一致");
  }
  const sourceBodies = input.bodyLayout.map((body, index) => {
    const rest = converted.sourceRest.joints[index];
    if (!body || body.index !== index || body.name !== rest.name ||
        body.parent_index !== rest.parentIndex ||
        body.parent_name !== (rest.parentIndex === -1 ? null : converted.sourceRest.joints[rest.parentIndex]?.name) ||
        !Array.isArray(body.joint_names) ||
        body.joint_names.some(name => typeof name !== "string" || !name.trim())) {
      throw new Error(`MuJoCo body_layout 与首帧拓扑/关节清单不一致：索引 ${index}`);
    }
    return {
      bodyName: body.name,
      parentBodyName: body.parent_name,
      jointNames: [...body.joint_names],
      restLocalPositionM: [...rest.position] as [number, number, number],
      restLocalQuaternion: [...rest.quaternion] as [number, number, number, number]
    };
  });
  const template = createMhrBodyPoseMappingTemplate({
    sourceModel: input.sourceModel,
    sourceBodies,
    targetMhrRestRig: input.targetMhrRestRig
  });
  return {
    template,
    sourceFrameCount: converted.frames.length,
    sourceBodyCount: sourceBodies.length,
    targetJointCount: input.targetMhrRestRig.joints.length
  };
}
