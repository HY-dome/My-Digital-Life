import { describe, expect, it } from "vitest";
import { createMujocoMhrMappingTemplateFromExport } from "./mujoco-mhr-mapping-template-adapter";
import type { MujocoExportedBodyLayout, } from "./mujoco-mhr-mapping-template-adapter";
import type { MujocoExportedTrajectoryFrame } from "./mujoco-trajectory-rig-adapter";
import type { RigSkeleton } from "./rig-retargeter";

const q: [number, number, number, number] = [0, 0, 0, 1];
const bodyLayout: MujocoExportedBodyLayout[] = [
  { index: 0, name: "world", parent_index: -1, parent_name: null, joint_names: [] },
  { index: 1, name: "pelvis", parent_index: 0, parent_name: "world", joint_names: ["pelvis_tx", "pelvis_ty"] },
  { index: 2, name: "femur_r", parent_index: 1, parent_name: "pelvis", joint_names: ["hip_flexion_r"] }
];
const frame: MujocoExportedTrajectoryFrame = {
  frame_index: 0, time_seconds: 0,
  body_local_poses: [
    { body_index: 0, name: "world", parent_index: -1, parent_name: null, position_m: [0, 0, 0], orientation_wxyz: [1, 0, 0, 0] },
    { body_index: 1, name: "pelvis", parent_index: 0, parent_name: "world", position_m: [0, 0, 1], orientation_wxyz: [1, 0, 0, 0] },
    { body_index: 2, name: "femur_r", parent_index: 1, parent_name: "pelvis", position_m: [0, -0.1, 0], orientation_wxyz: [1, 0, 0, 0] }
  ]
};
const target: RigSkeleton = { joints: Array.from({ length: 127 }, (_, i) => ({
  name: i === 0 ? "root" : `joint_${i}`, parentIndex: i === 0 ? -1 : 0,
  position: [0, 0, 0], quaternion: q, scale: [1, 1, 1]
})) };
const input = {
  sourceModel: { name: "MS-Human-700", version: "MuJoCo 3.16.0", modelFile: "MS-Human-700.xml",
    commit: "2d686957aefd5739cf4d2859a6acfd94c8f84400" },
  bodyLayout, frames: [frame], targetMhrRestRig: target
};
describe("MuJoCo export to MHR mapping template adapter", () => {
  it("builds a complete review worksheet from exporter body_layout and first keyframe", () => {
    const result = createMujocoMhrMappingTemplateFromExport(input);
    expect(result.sourceFrameCount).toBe(1);
    expect(result.sourceBodyCount).toBe(3);
    expect(result.targetJointCount).toBe(127);
    expect(result.template.mappings).toEqual([]);
    expect(result.template.source_body_inventory[1].jointNames).toEqual(["pelvis_tx", "pelvis_ty"]);
    expect(result.template.source_body_inventory[1].restLocalPositionM).toEqual([0, 0, 1]);
  });
  it("rejects body_layout and frame topology mismatches", () => {
    const mismatch = bodyLayout.map(body => ({ ...body }));
    mismatch[2].parent_name = "world";
    expect(() => createMujocoMhrMappingTemplateFromExport({
      ...input, bodyLayout: mismatch
    })).toThrow(/body_layout/);
  });
});
