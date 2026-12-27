import { describe, expect, it, vi } from "vitest";
import { MhrDeformClient, type MhrDeformRequest } from "./mhr-deform-client";
import { MhrRigFrameIngestor } from "./mhr-rig-frame-ingestor";
import { TimestampedRigPoseBuffer } from "./timestamped-rig-pose-buffer";

const request: MhrDeformRequest = {
  identity_coeffs: Array(45).fill(0),
  model_parameters: Array(204).fill(0),
  face_expr_coeffs: Array(72).fill(0)
};
const identity = [0, 0, 0, 1] as [number, number, number, number];
const response = {
  coordinate_units: "meters",
  vertex_count: 1,
  components_per_vertex: 3,
  encoding: "base64-float32-little-endian",
  vertices: "AAAAAAAAAAAAAAAA",
  skeleton: {
    space: "global", coordinate_units: "meters", quaternion_order: "xyzw",
    scale_semantics: "uniform_multiplicative", joint_count: 1,
    joints: [{ index: 0, name: "root", parent_index: -1,
      global_position_m: [0, 0, 0], global_rotation_xyzw: identity, global_scale: 1 }]
  }
};
const jsonResponse = (body: unknown, status = 200) => ({
  ok: status >= 200 && status < 300,
  status,
  json: async () => body,
  text: async () => JSON.stringify(body)
}) as Response;

describe("MhrDeformClient", () => {
  it("sends a validated one-shot request and returns the checked response", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(response));
    const client = new MhrDeformClient({ fetchImpl: fetchImpl as unknown as typeof fetch });
    await expect(client.deform(request)).resolves.toMatchObject({ vertex_count: 1, skeleton: { joint_count: 1 } });
    expect(fetchImpl).toHaveBeenCalledOnce();
    expect(fetchImpl).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({ method: "POST" }));
  });

  it("rejects malformed request dimensions before network access", async () => {
    const fetchImpl = vi.fn();
    const client = new MhrDeformClient({ fetchImpl: fetchImpl as unknown as typeof fetch });
    await expect(client.deform({ ...request, model_parameters: [0] })).rejects.toThrow(/204 finite numbers/);
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("rejects invalid response skeleton metadata", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse({
      ...response, skeleton: { ...response.skeleton, joint_count: 0 }
    }));
    const client = new MhrDeformClient({ fetchImpl: fetchImpl as unknown as typeof fetch });
    await expect(client.deform(request)).rejects.toThrow(/skeleton/);
  });

  it("rejects truncated vertex buffers and non-finite vertex values", async () => {
    const truncated = new MhrDeformClient({
      fetchImpl: (async () => jsonResponse({ ...response, vertices: "AA==" })) as typeof fetch
    });
    await expect(truncated.deform(request)).rejects.toThrow(/encoded vertex payload length mismatch|byte length mismatch/);
    const nonFinite = new MhrDeformClient({
      fetchImpl: (async () => jsonResponse({ ...response, vertices: "AACAfwAAAAAAAAAA" })) as typeof fetch
    });
    await expect(nonFinite.deform(request)).rejects.toThrow(/non-finite vertex component/);
  });

  it("rejects oversized vertex payloads before base64 decoding", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse({
      ...response, vertex_count: 11
    }));
    const client = new MhrDeformClient({
      maxVertexCount: 10,
      fetchImpl: fetchImpl as unknown as typeof fetch
    });
    await expect(client.deform(request)).rejects.toThrow(/vertex count exceeds configured limit: 11 > 10/);
    expect(fetchImpl).toHaveBeenCalledOnce();
  });

  it("rejects oversized encoded vertex strings before decoding", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse({
      ...response, vertices: "A".repeat(100_000)
    }));
    const client = new MhrDeformClient({
      fetchImpl: fetchImpl as unknown as typeof fetch
    });
    await expect(client.deform(request)).rejects.toThrow(/encoded vertex payload length mismatch/);
  });

  it("rejects an invalid configured vertex limit", () => {
    expect(() => new MhrDeformClient({ maxVertexCount: 0 })).toThrow(/maxVertexCount/);
    expect(() => new MhrDeformClient({ maxVertexCount: 1.5 })).toThrow(/maxVertexCount/);
  });

  it("surfaces HTTP failures and supports caller cancellation", async () => {
    const failed = new MhrDeformClient({ fetchImpl: (async () => jsonResponse({ detail: "model unavailable" }, 503)) as typeof fetch });
    await expect(failed.deform(request)).rejects.toThrow(/HTTP 503/);
    const controller = new AbortController();
    controller.abort();
    const client = new MhrDeformClient({ fetchImpl: vi.fn() as unknown as typeof fetch });
    await expect(client.deform(request, { signal: controller.signal })).rejects.toMatchObject({ name: "AbortError" });
  });

  it("does not apply a response after caller cancellation during JSON parsing", async () => {
    let beginJson!: () => void;
    let finishJson!: (value: unknown) => void;
    const jsonStarted = new Promise<void>((resolve) => { beginJson = resolve; });
    const fetchImpl = vi.fn(async () => ({
      ok: true, status: 200,
      json: async () => {
        beginJson();
        return await new Promise<unknown>((resolve) => { finishJson = resolve; });
      },
      text: async () => ""
    }) as Response);
    const client = new MhrDeformClient({ fetchImpl: fetchImpl as unknown as typeof fetch });
    const buffer = new TimestampedRigPoseBuffer();
    const ingestor = new MhrRigFrameIngestor(buffer);
    ingestor.start();
    const abort = new AbortController();
    const beforeIngest = vi.fn();
    const pending = client.requestAndIngest(request, ingestor, 30, {
      signal: abort.signal, beforeIngest
    });
    await jsonStarted;
    abort.abort();
    finishJson(response);
    await expect(pending).rejects.toMatchObject({ name: "AbortError" });
    expect(beforeIngest).not.toHaveBeenCalled();
    expect(buffer.size).toBe(0);
  });

  it("checks ingestor lifecycle before inference and ingests only when running", async () => {
    const fetchImpl = vi.fn(async () => jsonResponse(response));
    const client = new MhrDeformClient({ fetchImpl: fetchImpl as unknown as typeof fetch });
    const buffer = new TimestampedRigPoseBuffer();
    const ingestor = new MhrRigFrameIngestor(buffer);
    await expect(client.requestAndIngest(request, ingestor, 10)).resolves.toMatchObject({
      accepted: false, reason: "not-running"
    });
    expect(fetchImpl).not.toHaveBeenCalled();
    ingestor.start();
    await expect(client.requestAndIngest(request, ingestor, 20)).resolves.toMatchObject({
      accepted: true, sequence: 1, bufferedFrames: 1
    });
    expect(fetchImpl).toHaveBeenCalledOnce();
    expect(buffer.sample(20)?.skeleton.joints[0].name).toBe("root");
  });

  it("calls the default fetch implementation with the global receiver", async () => {
    const nativeFetch = vi.fn(function (this: typeof globalThis) {
      expect(this).toBe(globalThis);
      return Promise.resolve(new Response(JSON.stringify(response), { status: 200 }));
    });
    vi.stubGlobal("fetch", nativeFetch);
    try {
      await new MhrDeformClient().deform(request);
      expect(nativeFetch).toHaveBeenCalledOnce();
    } finally {
      vi.unstubAllGlobals();
    }
  });
});
