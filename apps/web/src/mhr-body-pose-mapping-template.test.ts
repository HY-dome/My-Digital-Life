import { describe, expect, it } from "vitest";
import { createMhrBodyPoseMappingTemplate } from "./mhr-body-pose-mapping-template";
import type { MhrBodyPoseSourceBody } from "./mhr-body-pose-mapping-audit";
import type { RigSkeleton } from "./rig-retargeter";

const q: [number, number, number, number] = [0, 0, 0, 1];
const sourceBodies: MhrBodyPoseSourceBody[] = [
  { bodyName: "world", parentBodyName: null, jointNames: [],
    restLocalPositionM: [0, 0, 0], restLocalQuaternion: q },
  { bodyName: "pelvis", parentBodyName: "world", jointNames: ["pelvis_tx", "pelvis_ty"],
    restLocalPositionM: [0, 0, 1], restLocalQuaternion: q },
  { bodyName: "femur_r", parentBodyName: "pelvis", jointNames: ["hip_flexion_r"],
    restLocalPositionM: [0, -0.1, 0], restLocalQuaternion: q }
];
const target: RigSkeleton = { joints: Array.from({ length: 127 }, (_, index) => ({
  name: index === 0 ? "root" : `joint_${index}`,
  parentIndex: index === 0 ? -1 : 0,
  position: [0, 0, 0], quaternion: q, scale: [1, 1, 1]
})) };
const input = {
  sourceModel: { name: "MS-Human-700", version: "3.16.0", modelFile: "MS-Human-700.xml",
    commit: "2d686957aefd5739cf4d2859a6acfd94c8f84400" },
  sourceBodies, targetMhrRestRig: target
};
describe("MHR body-pose mapping template", () => {
  it("exports complete inventories without inventing any body-to-joint mapping", () => {
    const result = createMhrBodyPoseMappingTemplate(input);
    expect(result.source_body_inventory).toHaveLength(3);
    expect(result.target_rig.joints).toHaveLength(127);
    expect(result.mappings).toEqual([]);
    expect(result.source_body_inventory.every(item => item.disposition === "pending_manual_review")).toBe(true);
    expect(result.source_body_inventory[1].jointNames).toEqual(["pelvis_tx", "pelvis_ty"]);
  });
  it("requires a fixed source version and complete body hierarchy", () => {
    expect(() => createMhrBodyPoseMappingTemplate({
      ...input, sourceModel: { ...input.sourceModel, commit: "" }
    })).toThrow(/固定的源模型/);
    expect(() => createMhrBodyPoseMappingTemplate({
      ...input, sourceBodies: sourceBodies.slice(1)
    })).toThrow(/根节点/);
  });
  it("rejects a target rig that is not exactly 127 joints", () => {
    expect(() => createMhrBodyPoseMappingTemplate({
      ...input, targetMhrRestRig: { joints: target.joints.slice(1) }
    })).toThrow(/127/);
  });
});
