import { describe, expect, it, vi } from "vitest";
import type { MhrPoseParameter } from "./mhr-pose-influence";
import type { MhrDeformRequest, MhrDeformResponse } from "./mhr-deform-client";
import type { RigSkeleton } from "./rig-retargeter";
import {
  applyMhrSimulationPoseToSurface,
  measureMhrMeshDeformation,
  MhrMeshRollbackError,
  MhrPoseFitRejectedError
} from "./mhr-simulation-pose-bridge";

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

function responseFor(target: RigSkeleton, rootOffsetX = 0, vertices = "AAAAAAAAAAAAAAAA"): MhrDeformResponse {
  const positions: Array<[number, number, number]> = [];
  const joints = target.joints.map((joint, index) => {
    const parent = joint.parentIndex < 0 ? [0, 0, 0] as [number, number, number] : positions[joint.parentIndex];
    const position = [
      parent[0] + joint.position[0] + (index === 0 ? rootOffsetX : 0),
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
    encoding: "base64-float32-little-endian", vertices,
    skeleton: {
      space: "global", coordinate_units: "meters", quaternion_order: "xyzw",
      scale_semantics: "uniform_multiplicative", joint_count: 127, joints
    }
  };
}



function baseInput(
  target: RigSkeleton,
  deform: (request: MhrDeformRequest) => Promise<MhrDeformResponse | null>
) {
  return {
    parameters: parameters(), targetRest: target, targetCurrent: target,
    baseline: Array(204).fill(0), identityCoefficients: Array(45).fill(0),
    expressionCoefficients: Array(72).fill(0), deform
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

  it("measures encoded mesh displacement against a captured baseline", () => {
    const target = rig();
    const moved = new Float32Array([0.01, 0, 0]);
    const bytes = new Uint8Array(moved.buffer);
    let binary = "";
    bytes.forEach((value) => { binary += String.fromCharCode(value); });
    const report = measureMhrMeshDeformation({
      response: responseFor(target, 0, btoa(binary)),
      baselineVertices: new Float32Array(3)
    });
    expect(report.status).toBe("observed");
    expect(report.displacement_rms_m).toBeCloseTo(0.01, 8);
  });

  it("does not expose a candidate mesh before skeleton readback passes", async () => {
    const target = rig();
    const original = Float32Array.from([0.1, 0.2, 0.3]);
    let current = original.slice();
    const applyCandidate = vi.fn(async () => { current = Float32Array.from([9, 9, 9]); });
    const rollbackCandidate = vi.fn(async (snapshot: unknown) => {
      if (!(snapshot instanceof Float32Array)) throw new Error("bad snapshot");
      current = snapshot.slice();
    });
    await expect(applyMhrSimulationPoseToSurface({
      ...baseInput(target, async () => responseFor(target, 0.05)),
      baselineVertices: original,
      meshTransaction: {
        captureSnapshot: () => original.slice(),
        applyCandidate,
        rollbackCandidate
      }
    })).rejects.toMatchObject({ code: "readback_fit_rejected" });
    expect(applyCandidate).not.toHaveBeenCalled();
    expect(rollbackCandidate).not.toHaveBeenCalled();
    expect(Array.from(current)).toEqual(Array.from(original));
  });

  it("does not apply an unchanged mesh when a non-neutral pose requires mesh evidence", async () => {
    const target = rig();
    const targetCurrent: RigSkeleton = {
      joints: target.joints.map((joint, index) => index === 1
        ? { ...joint, position: [joint.position[0] + 0.02, joint.position[1], joint.position[2]] }
        : joint)
    };
    const applyCandidate = vi.fn();
    const rollbackCandidate = vi.fn();
    await expect(applyMhrSimulationPoseToSurface({
      ...baseInput(target, async () => responseFor(target)),
      targetCurrent,
      baselineVertices: new Float32Array(3),
      requireMeshDeformationEvidence: true,
      meshTransaction: {
        captureSnapshot: () => new Float32Array(3),
        applyCandidate,
        rollbackCandidate
      }
    })).rejects.toMatchObject({ code: "mesh_deformation_rejected" });
    expect(applyCandidate).not.toHaveBeenCalled();
    expect(rollbackCandidate).not.toHaveBeenCalled();
  });

  it("rolls back after a partial candidate application failure", async () => {
    const target = rig();
    const original = Float32Array.from([1, 0, 0]);
    let current = original.slice();
    const rollbackCandidate = vi.fn(async (snapshot: unknown) => {
      current = (snapshot as Float32Array).slice();
    });
    await expect(applyMhrSimulationPoseToSurface({
      ...baseInput(target, async () => responseFor(target)),
      baselineVertices: original,
      meshTransaction: {
        captureSnapshot: () => original.slice(),
        applyCandidate: async () => {
          current = Float32Array.from([2, 2, 2]);
          throw new Error("partial vertex update");
        },
        rollbackCandidate
      }
    })).rejects.toMatchObject({ code: "mesh_apply_failed" });
    expect(rollbackCandidate).toHaveBeenCalledOnce();
    expect(Array.from(current)).toEqual(Array.from(original));
  });

  it("rolls back a stale candidate and never commits it", async () => {
    const target = rig();
    const original = Float32Array.from([0, 0, 0]);
    let current = original.slice();
    let stale = false;
    const commitCandidate = vi.fn();
    const rollbackCandidate = vi.fn(async (snapshot: unknown) => {
      current = (snapshot as Float32Array).slice();
    });
    await expect(applyMhrSimulationPoseToSurface({
      ...baseInput(target, async () => responseFor(target)),
      baselineVertices: original,
      isStale: () => stale,
      meshTransaction: {
        captureSnapshot: () => original.slice(),
        applyCandidate: async () => { stale = true; current = Float32Array.from([1, 1, 1]); },
        commitCandidate,
        rollbackCandidate
      }
    })).rejects.toMatchObject({ code: "stale_response_after_stop" });
    expect(commitCandidate).not.toHaveBeenCalled();
    expect(rollbackCandidate).toHaveBeenCalledOnce();
    expect(Array.from(current)).toEqual([0, 0, 0]);
  });

  it("rolls back when the request is aborted after candidate application", async () => {
    const target = rig();
    const controller = new AbortController();
    const original = Float32Array.from([0, 1, 0]);
    let current = original.slice();
    const rollbackCandidate = vi.fn(async (snapshot: unknown) => {
      current = (snapshot as Float32Array).slice();
    });
    await expect(applyMhrSimulationPoseToSurface({
      ...baseInput(target, async () => responseFor(target)),
      signal: controller.signal,
      baselineVertices: original,
      meshTransaction: {
        captureSnapshot: () => original.slice(),
        applyCandidate: async () => {
          current = Float32Array.from([4, 5, 6]);
          controller.abort();
        },
        rollbackCandidate
      }
    })).rejects.toMatchObject({ name: "AbortError" });
    expect(rollbackCandidate).toHaveBeenCalledOnce();
    expect(Array.from(current)).toEqual(Array.from(original));
  });

  it("reports a severe transaction error when commit and rollback both fail", async () => {
    const target = rig();
    const rollbackFailure = new Error("geometry buffer is disposed");
    const commitFailure = new Error("candidate commit failed");
    let caught: unknown;
    try {
      await applyMhrSimulationPoseToSurface({
        ...baseInput(target, async () => responseFor(target)),
        baselineVertices: new Float32Array(3),
        meshTransaction: {
          captureSnapshot: () => new Float32Array(3),
          applyCandidate: async () => undefined,
          commitCandidate: async () => { throw commitFailure; },
          rollbackCandidate: async () => { throw rollbackFailure; }
        }
      });
    } catch (error) {
      caught = error;
    }
    expect(caught).toBeInstanceOf(MhrMeshRollbackError);
    const severe = caught as MhrMeshRollbackError;
    expect(severe.code).toBe("mesh_rollback_failed");
    expect(severe.rollbackError).toBe(rollbackFailure);
    expect(severe.originalError).toMatchObject({ code: "mesh_apply_failed" });
    expect(severe.meshTransaction?.status).toBe("rollback_failed");
  });

  it("rejects incomplete transaction contracts before deforming", async () => {
    const target = rig();
    const deform = vi.fn(async () => responseFor(target));
    await expect(applyMhrSimulationPoseToSurface({
      ...baseInput(target, deform),
      baselineVertices: new Float32Array(3),
      meshTransaction: { applyCandidate: async () => undefined }
    })).rejects.toMatchObject({ code: "mesh_snapshot_failed" });
    expect(deform).not.toHaveBeenCalled();
  });

  it("commits only after mesh and readback gates pass", async () => {
    const target = rig();
    const commitCandidate = vi.fn();
    const rollbackCandidate = vi.fn();
    const result = await applyMhrSimulationPoseToSurface({
      ...baseInput(target, async () => responseFor(target)),
      baselineVertices: new Float32Array(3),
      meshTransaction: {
        captureSnapshot: () => new Float32Array(3),
        applyCandidate: async () => undefined,
        commitCandidate,
        rollbackCandidate
      }
    });
    expect(commitCandidate).toHaveBeenCalledOnce();
    expect(rollbackCandidate).not.toHaveBeenCalled();
    expect(result.meshTransaction.status).toBe("committed");
    expect(result.readbackFit.verdict).toBe("fit_accepted");
  });


  it("rejects a numerically converged solve whose residual exceeds the fit gate", async () => {
    const target = rig();
    const unreachable = rig();
    unreachable.joints[0].position[0] = 0.1;
    const deform = vi.fn(async () => responseFor(target));
    await expect(applyMhrSimulationPoseToSurface({
      ...baseInput(target, deform),
      targetCurrent: unreachable
    })).rejects.toMatchObject({ code: "solve_fit_rejected" });
    expect(deform).not.toHaveBeenCalled();
  });

  it("blocks deformation when the mesh snapshot cannot be captured", async () => {
    const target = rig();
    const deform = vi.fn(async () => responseFor(target));
    await expect(applyMhrSimulationPoseToSurface({
      ...baseInput(target, deform),
      baselineVertices: new Float32Array(3),
      meshTransaction: {
        captureSnapshot: async () => { throw new Error("position buffer unavailable"); },
        applyCandidate: async () => undefined,
        rollbackCandidate: async () => undefined
      }
    })).rejects.toMatchObject({ code: "mesh_snapshot_failed" });
    expect(deform).not.toHaveBeenCalled();
  });


  it("requires mesh displacement evidence by default for a non-neutral target pose", async () => {
    const rest = rig();
    const moved = rig();
    moved.joints[1].position[0] = 0.01;
    const applyCandidate = vi.fn();
    await expect(applyMhrSimulationPoseToSurface({
      ...baseInput(rest, async () => responseFor(moved)),
      targetCurrent: moved,
      baselineVertices: new Float32Array(3),
      meshTransaction: {
        captureSnapshot: () => new Float32Array(3),
        applyCandidate,
        rollbackCandidate: async () => undefined
      }
    })).rejects.toMatchObject({ code: "mesh_deformation_rejected" });
    expect(applyCandidate).not.toHaveBeenCalled();
  });

  it("allows an unchanged mesh for a neutral target pose without requiring displacement evidence", async () => {
    const target = rig();
    const result = await applyMhrSimulationPoseToSurface({
      ...baseInput(target, async () => responseFor(target)),
      baselineVertices: new Float32Array(3)
    });
    expect(result.meshDeformation.status).toBe("not_deformed");
    expect(result.meshTransaction.status).toBe("not_started");
  });

});
