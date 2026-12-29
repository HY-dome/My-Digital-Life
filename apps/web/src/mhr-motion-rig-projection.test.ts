import { describe, expect, it } from "vitest";
import { analyzeMhrMotionRigProjection } from "./mhr-motion-rig-projection";
import type { MhrPoseParameter } from "./mhr-pose-influence";
import type { MhrMotionClip } from "./mhr-motion-timeline";

const joints = Array.from({ length: 127 }, (_, index) => ({ index, name: `joint_${index}` }));
const parameters: MhrPoseParameter[] = Array.from({ length: 204 }, (_, index) => ({
  index, name: `pose_${index}`, label: `姿态参数 ${index}`, category: "test",
  min: -2, max: 2, bounded: true, value: 0, joints: [], joint_influences: []
}));
parameters[0] = {
  ...parameters[0], joints: ["joint_4"],
  joint_influences: [{ joint: "joint_4", channels: [{ channel: "translation_x", coefficient: 2 }] }]
};
parameters[1] = {
  ...parameters[1], joints: ["joint_4"],
  joint_influences: [{ joint: "joint_4", channels: [{ channel: "rotation_euler_z", coefficient: 0.5 }] }]
};
parameters[2] = {
  ...parameters[2], joints: ["joint_9"],
  joint_influences: [{ joint: "joint_9", channels: [{ channel: "translation_y", coefficient: -1 }] }]
};

function clip(second: number): MhrMotionClip {
  const first = Array(204).fill(0);
  const last = Array(204).fill(0);
  last[0] = second;
  last[1] = 0.4;
  last[2] = -0.5;
  return {
    version: 1, durationMs: 1000,
    keyframes: [
      { timeMs: 0, identityCoeffs: Array(45).fill(0), modelParameters: first, faceExpressionCoeffs: Array(72).fill(0) },
      { timeMs: 1000, identityCoeffs: Array(45).fill(0), modelParameters: last, faceExpressionCoeffs: Array(72).fill(0) }
    ]
  };
}

describe("MHR asset-derived rig-local motion projection", () => {
  it("projects coefficient changes into asset-defined local transform channels", () => {
    const result = analyzeMhrMotionRigProjection({ clip: clip(0.25), parameters, joints });
    expect(result.affectedJointCount).toBe(2);
    expect(result.affectedChannelCount).toBe(3);
    expect(result.topChannels).toEqual(expect.arrayContaining([
      expect.objectContaining({
        jointIndex: 4, jointName: "joint_4", channel: "translation_x",
        unit: "meters", maxAbsDelta: 0.5, maxAbsVelocityPerSecond: 0.5
      }),
      expect.objectContaining({
        jointIndex: 4, channel: "rotation_euler_z", unit: "radians",
        maxAbsDelta: 0.2
      }),
      expect.objectContaining({
        jointIndex: 9, channel: "translation_y", unit: "meters",
        maxAbsDelta: 0.5
      })
    ]));
    expect(result.projection).toBe("asset-derived-linear-rig-local-transform-estimate");
    expect(result.verification).toBe("not_verified_against_deform_response");
  });

  it("does not report channels that remain unchanged", () => {
    const result = analyzeMhrMotionRigProjection({ clip: clip(0), parameters, joints });
    expect(result.affectedChannelCount).toBe(2);
    expect(result.affectedJointCount).toBe(2);
  });

  it("rejects malformed rig and unknown joint influences", () => {
    expect(() => analyzeMhrMotionRigProjection({
      clip: clip(0.25), parameters, joints: joints.slice(0, 126)
    })).toThrow(/127-joint/);
    const invalid = parameters.map(parameter => ({ ...parameter, joint_influences: parameter.joint_influences }));
    invalid[0] = {
      ...invalid[0], joints: ["missing"],
      joint_influences: [{ joint: "missing", channels: [{ channel: "translation_x", coefficient: 1 }] }]
    };
    expect(() => analyzeMhrMotionRigProjection({ clip: clip(0.25), parameters: invalid, joints }))
      .toThrow(/unknown rig-joint/);
  });

  it("rejects non-finite projected channel values", () => {
    const invalid = parameters.map(parameter => ({ ...parameter, joint_influences: parameter.joint_influences }));
    invalid[0] = {
      ...invalid[0], joints: ["joint_4"],
      joint_influences: [{ joint: "joint_4", channels: [{ channel: "translation_x", coefficient: Number.MAX_VALUE }] }]
    };
    const extreme = clip(2);
    expect(() => analyzeMhrMotionRigProjection({ clip: extreme, parameters: invalid, joints }))
      .toThrow(/non-finite/);
  });
});
