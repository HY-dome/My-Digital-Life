import { describe, expect, it, vi } from "vitest";
import type { HumanModelAdapter, PoseSnapshot } from "./human-model-adapter";
import { MhrDeformClient, type MhrDeformRequest, type MhrDeformResponse } from "./mhr-deform-client";
import { MhrRigFrameIngestor } from "./mhr-rig-frame-ingestor";
import { MhrRigRuntimeController } from "./mhr-rig-runtime-controller";
import { RigPosePlaybackController } from "./rig-pose-playback-controller";
import { TimestampedRigPoseBuffer } from "./timestamped-rig-pose-buffer";
import type { RigRetargetConfig, RigSkeleton } from "./rig-retargeter";

const request: MhrDeformRequest = {
  identity_coeffs: Array(45).fill(0),
  model_parameters: Array(204).fill(0),
  face_expr_coeffs: Array(72).fill(0)
};
const identity: [number, number, number, number] = [0, 0, 0, 1];
const response = {
  coordinate_units: "meters", vertex_count: 1, components_per_vertex: 3,
  encoding: "base64-float32-little-endian", vertices: "AAAAAAAAAAAAAAAA",
  skeleton: {
    space: "global", coordinate_units: "meters", quaternion_order: "xyzw",
    scale_semantics: "uniform_multiplicative", joint_count: 1,
    joints: [{ index: 0, name: "root", parent_index: -1,
      global_position_m: [0, 0, 0], global_rotation_xyzw: identity, global_scale: 1 }]
  }
};
const oneRoot: RigSkeleton = { joints: [{
  name: "root", parentIndex: -1, position: [0, 0, 0],
  quaternion: identity, scale: [1, 1, 1]
}] };
const config: Omit<RigRetargetConfig, "sourceCurrent"> = {
  sourceRest: oneRoot, targetRest: oneRoot,
  sourceToTargetBasis: identity,
  mappings: [{ source: "root", target: "root", translationScale: 1, allowTranslation: true }]
};

function makeController(
  fetchImpl = vi.fn(async () => ({
    ok: true, status: 200, json: async () => response, text: async () => ""
  }) as Response),
  applyVertexPayload?: (payload: MhrDeformResponse) => void
) {
  const buffer = new TimestampedRigPoseBuffer();
  const ingestor = new MhrRigFrameIngestor(buffer);
  const playback = new RigPosePlaybackController(buffer, 0);
  const setPose = vi.fn((_pose: PoseSnapshot) => ({ applied: ["root"], missing: [] }));
  const adapter = { setPose } as unknown as HumanModelAdapter;
  const client = new MhrDeformClient({ fetchImpl: fetchImpl as typeof fetch });
  return {
    controller: new MhrRigRuntimeController(client, ingestor, playback, adapter, config, applyVertexPayload),
    buffer, ingestor, playback, setPose, fetchImpl
  };
}

describe("MhrRigRuntimeController", () => {
  it("requires explicit start, requests one frame at a time and applies a reviewed retarget", async () => {
    const runtime = makeController();
    await expect(runtime.controller.requestFrame(request, 100)).resolves.toMatchObject({
      accepted: false, reason: "not-running"
    });
    expect(runtime.fetchImpl).not.toHaveBeenCalled();

    runtime.controller.start();
    await expect(runtime.controller.requestFrame(request, 100)).resolves.toMatchObject({
      accepted: true, sequence: 1, bufferedFrames: 1
    });
    await runtime.controller.requestFrame(request, 200);
    expect(runtime.fetchImpl).toHaveBeenCalledTimes(2);
    expect(runtime.controller.play()).toBe(true);
    expect(runtime.controller.apply(200)).toMatchObject({ applied: ["root"], missing: [] });
    expect(runtime.setPose).toHaveBeenCalledOnce();
  });

  it("pause holds the sampled pose; stop aborts lifecycle and clears buffered frames", async () => {
    const runtime = makeController();
    runtime.controller.start();
    await runtime.controller.requestFrame(request, 100);
    expect(runtime.controller.play()).toBe(true);
    runtime.controller.apply(100);
    runtime.controller.pause();
    expect(runtime.controller.state).toBe("paused");
    expect(runtime.controller.apply(500)).toMatchObject({ applied: ["root"] });

    runtime.controller.stop();
    expect(runtime.controller.state).toBe("stopped");
    expect(runtime.buffer.size).toBe(0);
    expect(runtime.controller.apply(600)).toBeNull();
    await expect(runtime.controller.requestFrame(request, 700)).resolves.toMatchObject({
      accepted: false, reason: "not-running"
    });
    expect(runtime.fetchImpl).toHaveBeenCalledOnce();
  });


  it("applies caller-verified MHR vertices before committing the skeleton frame", async () => {
    const applyVertexPayload = vi.fn();
    const runtime = makeController(undefined, applyVertexPayload);
    runtime.controller.start();
    await expect(runtime.controller.requestFrame(request, 100)).resolves.toMatchObject({
      accepted: true, sequence: 1, bufferedFrames: 1
    });
    expect(applyVertexPayload).toHaveBeenCalledOnce();
    expect(applyVertexPayload).toHaveBeenCalledWith(expect.objectContaining({
      vertex_count: 1, vertices: response.vertices
    }));
    expect(runtime.buffer.size).toBe(1);
  });

  it("does not commit a skeleton frame when verified geometry application fails", async () => {
    const applyVertexPayload = vi.fn(() => { throw new Error("topology mismatch"); });
    const runtime = makeController(undefined, applyVertexPayload);
    runtime.controller.start();
    await expect(runtime.controller.requestFrame(request, 100)).rejects.toThrow(/topology mismatch/);
    expect(runtime.buffer.size).toBe(0);
  });

  it("rejects playback with no explicit mapping", () => {
    const runtime = makeController();
    expect(() => new MhrRigRuntimeController(
      new MhrDeformClient({ fetchImpl: runtime.fetchImpl as typeof fetch }),
      runtime.ingestor, runtime.playback,
      { setPose: runtime.setPose } as unknown as HumanModelAdapter,
      { ...config, mappings: [] }
    )).toThrow(/explicitly reviewed joint mapping/);
  });
});
