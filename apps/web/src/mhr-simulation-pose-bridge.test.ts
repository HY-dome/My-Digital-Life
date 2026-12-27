import { describe, expect, it, vi } from "vitest";
import type { MhrPoseParameter } from "./mhr-pose-influence";
import type { MhrDeformRequest, MhrDeformResponse } from "./mhr-deform-client";
import type { RigSkeleton } from "./rig-retargeter";
import { applyMhrSimulationPoseToSurface } from "./mhr-simulation-pose-bridge";

function rig(): RigSkeleton {
  return {
    joints: Array.from({ length: 127 }, (_, index) => ({
      name: `joint_${index}`,
      parentIndex: index === 0 ? -1 : index - 1,
      position: [0, index === 0 ? 0 : 0.01, 0] as [number, number, number],
      quaternion: [0, 0, 0, 1] as [number, number, number, number],
      scale: [1, 1, 1] as [number, number, number]
    }))
  };
}

function parameters(): MhrPoseParameter[] {
  return Array.from({ length: 204 }, (_, index) => ({
    index, name: `pose_${index}`, label: `参数 ${index}`, category: "test",
    min: index === 0 ? -1 : null, max: index === 0 ? 1 : null,
    bounded: index === 0, value: 0, joints: [], joint_influences: []
  }));
}

function responseFor(target: RigSkeleton): MhrDeformResponse {
  const positions: Array<[number, number, number]> = [];
  const joints = target.joints.map((joint, index) => {
    const parent = joint.parentIndex < 0 ? [0, 0, 0] as [number, number, number] : positions[joint.parentIndex];
    const position = [
      parent[0] + joint.position[0],
      parent[1] + joint.position[1],
      parent[2] + joint.position[2]
    ] as [number, number, number];
    positions[index] = position;
    return {
      index, name: joint.name, parent_index: joint.parentIndex,
      global_position_m: position,
      global_rotation_xyzw: [...joint.quaternion] as [number, number, number, number],
      global_scale: 1
    };
  });
  return {
    coordinate_units: "meters", vertex_count: 1, components_per_vertex: 3,
    encoding: "base64-float32-little-endian", vertices: "AAAAAAAAAAAAAAAA",
    skeleton: {
      space: "global", coordinate_units: "meters", quaternion_order: "xyzw",
      scale_semantics: "uniform_multiplicative", joint_count: 127, joints
    }
  };
}

describe("applyMhrSimulationPoseToSurface", () => {
  it("solves, submits and measures a complete MHR inference round-trip", async () => {
    const target = rig();
    const deform = vi.fn(async (request: MhrDeformRequest) => {
      expect(request.identity_coeffs).toHaveLength(45);
      expect(request.model_parameters).toHaveLength(204);
      expect(request.face_expr_coeffs).toHaveLength(72);
      return responseFor(target);
    });
    const result = await applyMhrSimulationPoseToSurface({
      parameters: parameters(), targetRest: target, targetCurrent: target,
      baseline: Array(204).fill(0), identityCoefficients: Array(45).fill(0),
      expressionCoefficients: Array(72).fill(0), deform
    });
    expect(deform).toHaveBeenCalledOnce();
    expect(result.roundTrip.position_rms_m).toBeLessThan(1e-8);
    expect(result.roundTrip.rotation_max_degrees).toBeLessThan(1e-6);
    expect(result.solve.execution).toBe("not_executed");
  });

  it("rejects a surface that declines the deformation request", async () => {
    const target = rig();
    await expect(applyMhrSimulationPoseToSurface({
      parameters: parameters(), targetRest: target, targetCurrent: target,
      baseline: Array(204).fill(0), identityCoefficients: Array(45).fill(0),
      expressionCoefficients: Array(72).fill(0), deform: async () => null
    })).rejects.toThrow(/did not accept/);
  });

  it("does not submit when the caller has already aborted", async () => {
    const target = rig();
    const controller = new AbortController();
    controller.abort();
    const deform = vi.fn(async () => responseFor(target));
    await expect(applyMhrSimulationPoseToSurface({
      parameters: parameters(), targetRest: target, targetCurrent: target,
      baseline: Array(204).fill(0), identityCoefficients: Array(45).fill(0),
      expressionCoefficients: Array(72).fill(0), signal: controller.signal, deform
    })).rejects.toThrow(/aborted/);
    expect(deform).not.toHaveBeenCalled();
  });
});
