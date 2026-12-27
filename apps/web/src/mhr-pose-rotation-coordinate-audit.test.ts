import { describe, expect, it } from "vitest";
import type { MhrPoseParameter } from "./mhr-pose-influence";
import { auditMhrPoseRotationCoordinates } from "./mhr-pose-rotation-coordinate-audit";

function makeParameters(): MhrPoseParameter[] {
  return Array.from({ length: 204 }, (_, index) => ({
    index,
    name: `pose_${index}`,
    label: `姿态参数 ${index}`,
    category: "测试",
    min: -1,
    max: 1,
    bounded: true,
    value: 0,
    joints: [],
    joint_influences: []
  }));
}

describe("MHR pose rotation coordinate audit", () => {
  it("identifies a single-joint single-Euler-channel model coordinate without promoting it to a physical actuator", () => {
    const parameters = makeParameters();
    parameters[0] = {
      ...parameters[0],
      joints: ["r_elbow"],
      joint_influences: [{
        joint: "r_elbow",
        channels: [{ channel: "rotation_euler_y", coefficient: -0.75 }]
      }]
    };
    const result = auditMhrPoseRotationCoordinates(parameters)[0];
    expect(result.classification).toBe("direct_single_joint_rotation_channel");
    expect(result.rotation_channel).toBe("rotation_euler_y");
    expect(result.euler_basis_axis_local).toEqual([0, 1, 0]);
    expect(result.transform_coefficient).toBe(-0.75);
    expect(result.dynamics_actuator_ready).toBe(false);
    expect(result.parameter_range).toEqual({ min: -1, max: 1 });
  });

  it("classifies coupled parameters affecting multiple rig joints", () => {
    const parameters = makeParameters();
    parameters[1] = {
      ...parameters[1],
      joints: ["spine", "neck"],
      joint_influences: [
        { joint: "spine", channels: [{ channel: "rotation_euler_x", coefficient: 1 }] },
        { joint: "neck", channels: [{ channel: "rotation_euler_x", coefficient: 0.5 }] }
      ]
    };
    expect(auditMhrPoseRotationCoordinates(parameters)[1].classification)
      .toBe("coupled_multiple_joints");
  });

  it("does not treat translation, scale or mixed channels as revolute coordinates", () => {
    const parameters = makeParameters();
    parameters[2] = {
      ...parameters[2],
      joints: ["root"],
      joint_influences: [{ joint: "root", channels: [
        { channel: "translation_x", coefficient: 1 },
        { channel: "log2_scale", coefficient: 0.2 }
      ] }]
    };
    parameters[3] = {
      ...parameters[3],
      joints: ["wrist"],
      joint_influences: [{ joint: "wrist", channels: [
        { channel: "rotation_euler_x", coefficient: 1 },
        { channel: "rotation_euler_z", coefficient: 0.2 }
      ] }]
    };
    expect(auditMhrPoseRotationCoordinates(parameters)[2].classification)
      .toBe("translation_or_scale_only");
    expect(auditMhrPoseRotationCoordinates(parameters)[3].classification)
      .toBe("mixed_or_multiple_transform_channels");
  });

  it("marks a single rotation channel without a finite asset range as non-actuator-ready", () => {
    const parameters = makeParameters();
    parameters[4] = {
      ...parameters[4],
      bounded: false,
      min: null,
      max: null,
      joints: ["knee"],
      joint_influences: [{
        joint: "knee",
        channels: [{ channel: "rotation_euler_z", coefficient: 1 }]
      }]
    };
    const result = auditMhrPoseRotationCoordinates(parameters)[4];
    expect(result.classification).toBe("direct_single_joint_rotation_channel");
    expect(result.parameter_range).toBeNull();
    expect(result.dynamics_actuator_ready).toBe(false);
    expect(result.reason).toContain("未提供有效有限范围");
  });

  it("rejects incomplete parameter sets and duplicate parameter identities", () => {
    expect(() => auditMhrPoseRotationCoordinates(makeParameters().slice(0, 203)))
      .toThrow(/204/);
    const parameters = makeParameters();
    parameters[1] = { ...parameters[1], name: parameters[0].name };
    expect(() => auditMhrPoseRotationCoordinates(parameters)).toThrow(/Invalid/);
  });
});
