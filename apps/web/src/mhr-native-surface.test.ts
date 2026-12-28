import { beforeEach, describe, expect, it, vi } from "vitest";
import * as THREE from "three";
import { MhrNativeSurfaceController } from "./mhr-native-surface";
import type { MhrDeformResponse } from "./mhr-deform-client";

function makeGeometry() {
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.BufferAttribute(new Float32Array(9), 3));
  geometry.setIndex([0, 1, 2]);
  geometry.userData.mhrTopology = { vertexCount: 3, triangleCount: 1, encoding: "base64-uint32-little-endian" };
  return geometry;
}

function response(vertices: number[] = [0, 0, 0, 1, 0, 0, 0, 1, 0]): MhrDeformResponse {
  const bytes = new ArrayBuffer(vertices.length * 4);
  const view = new DataView(bytes);
  vertices.forEach((value, index) => view.setFloat32(index * 4, value, true));
  const binary = Array.from(new Uint8Array(bytes), (value) => String.fromCharCode(value)).join("");
  return {
    coordinate_units: "meters",
    vertex_count: 3,
    components_per_vertex: 3,
    encoding: "base64-float32-little-endian",
    vertices: btoa(binary),
    skeleton: {} as MhrDeformResponse["skeleton"]
  };
}

const request = {
  identity_coeffs: Array(45).fill(0),
  model_parameters: Array(204).fill(0),
  face_expr_coeffs: Array(72).fill(0)
};

describe("MhrNativeSurfaceController", () => {
  let scene: THREE.Scene;
  let controller: MhrNativeSurfaceController;
  let deform: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    scene = new THREE.Scene();
    deform = vi.fn(async () => response());
    controller = new MhrNativeSurfaceController(
      scene,
      { load: vi.fn(async () => makeGeometry()) },
      { deform } as never
    );
  });

  it("loads topology once and adds one persistent native mesh", async () => {
    await controller.initialize();
    const geometry = controller.mesh.geometry;
    expect(controller.state).toBe("ready");
    expect(scene.children).toContain(controller.mesh);
    expect(controller.mesh.visible).toBe(true);
    await controller.deform(request);
    expect(controller.mesh.geometry).toBe(geometry);
    expect(Array.from((geometry.getAttribute("position") as THREE.BufferAttribute).array))
      .toEqual([0, 0, 0, 1, 0, 0, 0, 1, 0]);
    expect(deform).toHaveBeenCalledTimes(1);
  });

  it("blocks new deformation while paused or stopped", async () => {
    await controller.initialize();
    controller.pause();
    expect(await controller.deform(request)).toBeNull();
    controller.resume();
    expect(controller.state).toBe("ready");
    expect(await controller.deform(request)).not.toBeNull();
    controller.stop();
    expect(await controller.deform(request)).toBeNull();
    expect(deform).toHaveBeenCalledTimes(1);
    expect(controller.mesh.visible).toBe(false);
  });

  it("aborts in-flight inference on pause and never applies its late response", async () => {
    await controller.initialize();
    let finish!: (value: MhrDeformResponse) => void;
    let requestSignal!: AbortSignal;
    deform.mockImplementationOnce((_payload: unknown, options: { signal: AbortSignal }) => {
      requestSignal = options.signal;
      return new Promise((resolve) => { finish = resolve; });
    });
    const pending = controller.deform(request);
    await Promise.resolve();
    controller.pause();
    expect(requestSignal.aborted).toBe(true);
    finish(response([9, 9, 9, 9, 9, 9, 9, 9, 9]));
    expect(await pending).toBeNull();
    expect(Array.from((controller.mesh.geometry.getAttribute("position") as THREE.BufferAttribute).array))
      .toEqual([0, 0, 0, 0, 0, 0, 0, 0, 0]);
  });

  it("aborts in-flight inference on emergency stop and requires reset", async () => {
    await controller.initialize();
    let finish!: (value: MhrDeformResponse) => void;
    let requestSignal!: AbortSignal;
    deform.mockImplementationOnce((_payload: unknown, options: { signal: AbortSignal }) => {
      requestSignal = options.signal;
      return new Promise((resolve) => { finish = resolve; });
    });
    const pending = controller.deform(request);
    await Promise.resolve();
    controller.stop();
    expect(controller.state).toBe("stopped");
    expect(requestSignal.aborted).toBe(true);
    finish(response([8, 8, 8, 8, 8, 8, 8, 8, 8]));
    expect(await pending).toBeNull();
    expect(controller.mesh.visible).toBe(false);
    expect(await controller.deform(request)).toBeNull();
    controller.reset();
    expect(controller.state).toBe("ready");
    expect(controller.mesh.visible).toBe(true);
  });


  it("allows a fresh request after resume while an aborted request is still unwinding", async () => {
    await controller.initialize();
    let finishOld!: (value: MhrDeformResponse) => void;
    deform.mockImplementationOnce(() => new Promise((resolve) => { finishOld = resolve; }));
    const oldRequest = controller.deform(request);
    await Promise.resolve();
    controller.pause();
    controller.resume();

    const freshResponse = response();
    deform.mockResolvedValueOnce(freshResponse);
    expect(await controller.deform(request)).toBe(freshResponse);

    finishOld(response([7, 7, 7, 7, 7, 7, 7, 7, 7]));
    expect(await oldRequest).toBeNull();
    expect(Array.from((controller.mesh.geometry.getAttribute("position") as THREE.BufferAttribute).array))
      .toEqual([0, 0, 0, 1, 0, 0, 0, 1, 0]);
  });


  it("allows reset to reopen a paused surface", async () => {
    await controller.initialize();
    controller.pause();
    expect(controller.state).toBe("paused");
    controller.reset();
    expect(controller.state).toBe("ready");
    expect(controller.mesh.visible).toBe(true);
    expect(await controller.deform(request)).not.toBeNull();
  });

  it("rejects a deformation whose vertex count differs from topology", async () => {
    await controller.initialize();
    deform.mockResolvedValueOnce({ ...response(), vertex_count: 4 });
    await expect(controller.deform(request)).rejects.toThrow(/does not match/);
  });


  it("rejects a corrupted native index buffer before applying deformation", async () => {
    await controller.initialize();
    controller.mesh.geometry.setIndex([0, 1]);
    await expect(controller.deform(request)).rejects.toThrow(/does not match the loaded native topology/);
    expect(Array.from((controller.mesh.geometry.getAttribute("position") as THREE.BufferAttribute).array))
      .toEqual([0, 0, 0, 0, 0, 0, 0, 0, 0]);
  });

  it("prevents concurrent inference requests", async () => {
    await controller.initialize();
    let finish!: (value: MhrDeformResponse) => void;
    deform.mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
    const first = controller.deform(request);
    await expect(controller.deform(request)).rejects.toThrow(/already in flight/);
    finish(response());
    await first;
  });

  it("disposes geometry and removes the mesh", async () => {
    await controller.initialize();
    controller.dispose();
    expect(controller.state).toBe("disposed");
    expect(scene.children).not.toContain(controller.mesh);
    await expect(controller.initialize()).rejects.toThrow(/disposed/);
  });
});


  it("captures and restores the exact native vertex buffer", async () => {
    await controller.initialize();
    const snapshot = controller.snapshotVertexPositions();
    expect(snapshot).toBeInstanceOf(Float32Array);
    controller.applyDeformedVertices(response([2, 2, 2, 3, 3, 3, 4, 4, 4]));
    expect(Array.from((controller.mesh.geometry.getAttribute("position") as THREE.BufferAttribute).array))
      .toEqual([2, 2, 2, 3, 3, 3, 4, 4, 4]);
    controller.restoreVertexPositions(snapshot as Float32Array);
    expect(Array.from((controller.mesh.geometry.getAttribute("position") as THREE.BufferAttribute).array))
      .toEqual([0, 0, 0, 0, 0, 0, 0, 0, 0]);
  });

  it("returns a candidate without mutating the visible mesh when commit is disabled", async () => {
    await controller.initialize();
    const candidate = response([5, 5, 5, 6, 6, 6, 7, 7, 7]);
    deform.mockResolvedValueOnce(candidate);
    const result = await controller.deform(request, { commit: false });
    expect(result).toBe(candidate);
    expect(Array.from((controller.mesh.geometry.getAttribute("position") as THREE.BufferAttribute).array))
      .toEqual([0, 0, 0, 0, 0, 0, 0, 0, 0]);
    controller.applyDeformedVertices(candidate);
    expect(Array.from((controller.mesh.geometry.getAttribute("position") as THREE.BufferAttribute).array))
      .toEqual([5, 5, 5, 6, 6, 6, 7, 7, 7]);
  });
