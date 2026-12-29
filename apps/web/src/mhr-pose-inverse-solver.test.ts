import { describe, expect, it } from "vitest";
import * as THREE from "three";
import type { MhrPoseParameter } from "./mhr-pose-influence";
import type { RigSkeleton } from "./rig-retargeter";
import { measureMhrPoseRoundTrip, solveMhrPoseParametersFromRigPose } from "./mhr-pose-inverse-solver";

function rig(): RigSkeleton {
  return {
    joints: Array.from({ length: 127 }, (_, index) => ({
      name: `joint_${index}`,
      parentIndex: index === 0 ? -1 : index - 1,
      position: [0, index * 0.01, 0] as [number, number, number],
      quaternion: [0, 0, 0, 1] as [number, number, number, number],
      scale: [1, 1, 1] as [number, number, number]
    }))
  };
}

function parameters(): MhrPoseParameter[] {
  return Array.from({ length: 204 }, (_, index) => ({
    index,
    name: `pose_${index}`,
    label: `姿态参数 ${index}`,
    category: "test",
    min: index < 2 ? -1 : null,
    max: index < 2 ? 1 : null,
    bounded: index < 2,
    value: 0,
    joints: index === 0 ? ["joint_1"] : index === 1 ? ["joint_2"] : [],
    joint_influences: index === 0
      ? [{ joint: "joint_1", channels: [{ channel: "translation_x", coefficient: 2 }] }]
      : index === 1
        ? [{ joint: "joint_2", channels: [{ channel: "rotation_euler_y", coefficient: 0.5 }] }]
        : []
  }));
}

describe("solveMhrPoseParametersFromRigPose", () => {
  it("solves explicit local translation and Euler rotation influences", () => {
    const rest = rig();
    const current = rig();
    current.joints[1].position[0] = 0.4;
    current.joints[2].quaternion = new THREE.Quaternion().setFromEuler(
      new THREE.Euler(0, 0.3, 0, "XYZ")
    ).toArray() as [number, number, number, number];

    const result = solveMhrPoseParametersFromRigPose({
      parameters: parameters(),
      targetRest: rest,
      targetCurrent: current,
      options: { regularization: 1e-9, tolerance: 1e-10 }
    });

    expect(result.model_parameters[0]).toBeCloseTo(0.2, 5);
    expect(result.model_parameters[1]).toBeCloseTo(0.6, 5);
    expect(result.residual_rms).toBeLessThan(1e-5);
    expect(result.model_status).toBe("linear_influence_estimate");
    expect(result.verification).toBe("requires_mhr_deform_round_trip");
  });

  it("keeps unbounded parameters fixed and reports their unexplained target residual", () => {
    const rest = rig();
    const current = rig();
    current.joints[1].position[0] = 0.25;
    const metadata = parameters();
    metadata[0] = { ...metadata[0], joints: [], joint_influences: [] };
    metadata[2] = {
      ...metadata[2],
      joints: ["joint_1"],
      joint_influences: [{ joint: "joint_1", channels: [{ channel: "translation_x", coefficient: 1 }] }]
    };
    const result = solveMhrPoseParametersFromRigPose({
      parameters: metadata,
      targetRest: rest,
      targetCurrent: current
    });
    expect(result.model_parameters[2]).toBe(0);
    expect(result.residual_max).toBeCloseTo(0.25, 6);
  });

  it("clamps bounded parameters to asset-declared limits", () => {
    const rest = rig();
    const current = rig();
    current.joints[1].position[0] = 2;
    const metadata = parameters();
    metadata[0] = {
      ...metadata[0],
      min: -0.5,
      max: 0.5,
      joint_influences: [{ joint: "joint_1", channels: [{ channel: "translation_x", coefficient: 1 }] }]
    };
    const result = solveMhrPoseParametersFromRigPose({
      parameters: metadata,
      targetRest: rest,
      targetCurrent: current
    });
    expect(result.model_parameters[0]).toBeCloseTo(0.5, 6);
    expect(result.residual_max).toBeCloseTo(1.5, 6);
  });

  it("rejects incomplete rigs, mismatched topology and non-uniform scale", () => {
    const rest = rig();
    const current = rig();
    expect(() => solveMhrPoseParametersFromRigPose({
      parameters: parameters(), targetRest: { joints: rest.joints.slice(1) }, targetCurrent: current
    })).toThrow(/127-joint/);

    current.joints[1].parentIndex = -1;
    expect(() => solveMhrPoseParametersFromRigPose({
      parameters: parameters(), targetRest: rest, targetCurrent: current
    })).toThrow(/does not match rest topology/);

    current.joints[1].parentIndex = 0;
    current.joints[1].scale = [1, 1.1, 1];
    expect(() => solveMhrPoseParametersFromRigPose({
      parameters: parameters(), targetRest: rest, targetCurrent: current
    })).toThrow(/uniform joint scale/);
  });

  it("rejects invalid influence metadata and out-of-range baselines", () => {
    const rest = rig();
    const current = rig();
    const metadata = parameters();
    metadata[0] = {
      ...metadata[0],
      joint_influences: [{ joint: "missing_joint", channels: [{ channel: "translation_x", coefficient: 1 }] }]
    };
    expect(() => solveMhrPoseParametersFromRigPose({
      parameters: metadata, targetRest: rest, targetCurrent: current
    })).toThrow(/invalid joint influence/);

    expect(() => solveMhrPoseParametersFromRigPose({
      parameters: parameters(), targetRest: rest, targetCurrent: current,
      baseline: [2, ...Array(203).fill(0)]
    })).toThrow(/outside its asset-declared range/);
  });

  it("measures a returned MHR global skeleton against the retargeted local pose", () => {
    const target = rig();
    const globalPositions: Array<[number, number, number]> = [];
    const globalJoints = target.joints.map((joint, index) => {
      const parentPosition = joint.parentIndex < 0 ? [0, 0, 0] as [number, number, number] : globalPositions[joint.parentIndex];
      const position = [
        parentPosition[0] + joint.position[0],
        parentPosition[1] + joint.position[1],
        parentPosition[2] + joint.position[2]
      ] as [number, number, number];
      globalPositions[index] = position;
      return {
        index, name: joint.name, parent_index: joint.parentIndex,
        global_position_m: position,
        global_rotation_xyzw: [...joint.quaternion] as [number, number, number, number],
        global_scale: joint.scale[0]
      };
    });
    const metrics = measureMhrPoseRoundTrip(target, {
      space: "global", coordinate_units: "meters", quaternion_order: "xyzw",
      scale_semantics: "uniform_multiplicative", joint_count: 127, joints: globalJoints
    });
    expect(metrics.joint_count).toBe(127);
    expect(metrics.position_rms_m).toBeLessThan(1e-8);
    expect(metrics.position_max_m).toBeLessThan(1e-8);
    expect(metrics.rotation_max_degrees).toBeLessThan(1e-6);
    expect(metrics.verification).toBe("measured_from_mhr_deform_response");
  });

  it("rejects malformed parameter identity and non-finite runtime values", () => {
    const rest = rig();
    const current = rig();
    const missingName = parameters();
    missingName[7] = { ...missingName[7], name: " " };
    expect(() => solveMhrPoseParametersFromRigPose({
      parameters: missingName, targetRest: rest, targetCurrent: current
    })).toThrow(/metadata is invalid/);

    const nonFiniteValue = parameters();
    nonFiniteValue[7] = { ...nonFiniteValue[7], value: Number.NaN };
    expect(() => solveMhrPoseParametersFromRigPose({
      parameters: nonFiniteValue, targetRest: rest, targetCurrent: current
    })).toThrow(/metadata is invalid/);
  });

  it("rejects influence coefficients whose squared magnitude overflows", () => {
    const metadata = parameters();
    metadata[0] = {
      ...metadata[0],
      joint_influences: [{
        joint: "joint_1",
        channels: [{ channel: "translation_x", coefficient: 1e200 }]
      }]
    };
    expect(() => solveMhrPoseParametersFromRigPose({
      parameters: metadata, targetRest: rig(), targetCurrent: rig()
    })).toThrow(/invalid transform channel coefficient/);
  });

  it("rejects finite input coordinates whose derived channel delta overflows", () => {
    const rest = rig();
    const current = rig();
    rest.joints[1].position[0] = -1e308;
    current.joints[1].position[0] = 1e308;
    expect(() => solveMhrPoseParametersFromRigPose({
      parameters: parameters(), targetRest: rest, targetCurrent: current
    })).toThrow(/finite numeric range/);
  });

  it("rejects baseline and influence products that overflow during residual construction", () => {
    const metadata = parameters();
    metadata[0] = {
      ...metadata[0], min: -1e308, max: 1e308, value: 1e308,
      joint_influences: [{
        joint: "joint_1",
        channels: [{ channel: "translation_x", coefficient: 1e150 }]
      }]
    };
    const baseline = Array(204).fill(0) as number[];
    baseline[0] = 1e308;
    expect(() => solveMhrPoseParametersFromRigPose({
      parameters: metadata, targetRest: rig(), targetCurrent: rig(), baseline
    })).toThrow(/baseline produces non-finite target residuals/);
  });

});
