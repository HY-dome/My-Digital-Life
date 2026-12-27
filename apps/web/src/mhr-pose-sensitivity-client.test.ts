import { describe, expect, it, vi } from "vitest";
import { MhrPoseSensitivityClient } from "./mhr-pose-sensitivity-client";

const baseline = {
  identity_coeffs: Array(45).fill(0),
  model_parameters: Array(204).fill(0),
  face_expr_coeffs: Array(72).fill(0)
};

const result = {
  model_family: "MHR v1.2.2",
  experiment: "single_parameter_finite_difference",
  verification: "model_response_only_not_anatomical_validation",
  parameter: {
    index: 4, name: "pose_4", baseline_value: 0, perturbed_value: 0.1,
    delta: 0.1, asset_min: -1, asset_max: 1
  },
  response: {
    changed_joint_count: 1, joint_deltas: [{ joint_index: 2, joint_name: "joint_2", translation_delta_m: [0.001, 0, 0], rotation_delta_degrees: 0.5, scale_delta: 0 }], vertex_count: 100,
    vertex_displacement_rms_m: 0.002, vertex_displacement_max_m: 0.01
  },
  limitations: ["不是生物力学测量"]
};

const response = (body: unknown, status = 200) => ({
  ok: status >= 200 && status < 300,
  status,
  json: async () => body,
  text: async () => JSON.stringify(body)
}) as Response;

describe("MhrPoseSensitivityClient", () => {
  it("posts one explicit finite-difference experiment and validates the result", async () => {
    const fetchImpl = vi.fn(async () => response(result));
    const client = new MhrPoseSensitivityClient({ fetchImpl: fetchImpl as unknown as typeof fetch });
    await expect(client.run(baseline, 4, 0.1)).resolves.toMatchObject({
      experiment: "single_parameter_finite_difference",
      response: { changed_joint_count: 1, vertex_count: 100, joint_deltas: [{ joint_name: "joint_2" }] }
    });
    expect(fetchImpl).toHaveBeenCalledWith(
      "http://127.0.0.1:8892/api/v1/pose-sensitivity",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ baseline, parameter_index: 4, delta: 0.1 })
      })
    );
  });

  it("rejects invalid coefficient dimensions and experiment parameters before network access", async () => {
    const fetchImpl = vi.fn();
    const client = new MhrPoseSensitivityClient({ fetchImpl: fetchImpl as unknown as typeof fetch });
    await expect(client.run({ ...baseline, model_parameters: Array(203).fill(0) }, 4, 0.1))
      .rejects.toThrow(/dimensions/);
    await expect(client.run(baseline, 204, 0.1)).rejects.toThrow(/between 0 and 203/);
    await expect(client.run(baseline, 4, 1)).rejects.toThrow(/less than 1/);
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("rejects malformed metrics rather than displaying untrusted results", async () => {
    const client = new MhrPoseSensitivityClient({
      fetchImpl: (async () => response({
        ...result,
        response: { ...result.response, vertex_displacement_max_m: Number.NaN }
      })) as unknown as typeof fetch
    });
    await expect(client.run(baseline, 4, 0.1)).rejects.toThrow(/metrics are invalid/);
  });

  it("rejects a response for a different parameter or perturbation", async () => {
    const client = new MhrPoseSensitivityClient({
      fetchImpl: (async () => response({
        ...result,
        parameter: { ...result.parameter, index: 5 }
      })) as unknown as typeof fetch
    });
    await expect(client.run(baseline, 4, 0.1)).rejects.toThrow(/does not match the requested parameter experiment/);
  });

  it("rejects internally inconsistent displacement metrics", async () => {
    const client = new MhrPoseSensitivityClient({
      fetchImpl: (async () => response({
        ...result,
        response: { ...result.response, vertex_displacement_rms_m: 0.02 }
      })) as unknown as typeof fetch
    });
    await expect(client.run(baseline, 4, 0.1)).rejects.toThrow(/metrics are invalid/);
  });

  it("surfaces service errors with their HTTP status", async () => {
    const client = new MhrPoseSensitivityClient({
      fetchImpl: (async () => response("not ready", 503)) as unknown as typeof fetch
    });
    await expect(client.run(baseline, 4, 0.1)).rejects.toThrow(/HTTP 503/);
  });

  it("honors caller cancellation", async () => {
    const abort = new AbortController();
    abort.abort();
    const client = new MhrPoseSensitivityClient({ fetchImpl: vi.fn() as unknown as typeof fetch });
    await expect(client.run(baseline, 4, 0.1, { signal: abort.signal })).rejects.toThrow(/aborted/);
  });

  it("calls the default fetch implementation with the global receiver", async () => {
    const nativeFetch = vi.fn(function (this: typeof globalThis) {
      expect(this).toBe(globalThis);
      return Promise.resolve(new Response(JSON.stringify(result), { status: 200 }));
    });
    vi.stubGlobal("fetch", nativeFetch);
    try {
      await new MhrPoseSensitivityClient().run(baseline, 4, 0.1);
      expect(nativeFetch).toHaveBeenCalledOnce();
    } finally {
      vi.unstubAllGlobals();
    }
  });
});
