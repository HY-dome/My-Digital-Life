import * as THREE from "three";
import { describe, expect, it, vi } from "vitest";
import { createMhrBufferGeometry, MhrTopologyClient, updateMhrGeometryAfterTopologyCheck, verifyMhrGeometryTopology, type MhrTopologyResponse } from "./mhr-topology";

function topology(indices: number[] = [0, 1, 2]): MhrTopologyResponse {
  const bytes = new ArrayBuffer(indices.length * 4);
  const view = new DataView(bytes);
  indices.forEach((value, index) => view.setUint32(index * 4, value, true));
  const binary = Array.from(new Uint8Array(bytes), (value) => String.fromCharCode(value)).join("");
  return {
    vertex_count: 3,
    triangle_count: indices.length / 3,
    index_count: indices.length,
    encoding: "base64-uint32-little-endian",
    indices: btoa(binary)
  };
}

describe("createMhrBufferGeometry", () => {
  it("creates one persistent indexed geometry with the native MHR topology", () => {
    const geometry = createMhrBufferGeometry(topology());
    expect(geometry.getAttribute("position").count).toBe(3);
    expect(Array.from(geometry.getIndex()!.array)).toEqual([0, 1, 2]);
    expect(geometry.userData.mhrTopology).toEqual({
      vertexCount: 3,
      triangleCount: 1,
      encoding: "base64-uint32-little-endian"
    });
    geometry.dispose();
  });

  it("rejects indices outside the declared vertex range", () => {
    expect(() => createMhrBufferGeometry(topology([0, 1, 3])))
      .toThrow(/exceeds vertex count/);
  });

  it("rejects inconsistent counts, malformed base64 and excessive topology", () => {
    expect(() => createMhrBufferGeometry({ ...topology(), index_count: 4 }))
      .toThrow(/invalid metadata/);
    expect(() => createMhrBufferGeometry({ ...topology(), indices: "not base64!" }))
      .toThrow(/encoded byte length mismatch|not valid base64/);
    expect(() => createMhrBufferGeometry(topology(), { maxTriangleCount: 0 }))
      .toThrow(/limits must be positive/);
    expect(() => createMhrBufferGeometry(topology(), { maxVertexCount: 2 }))
      .toThrow(/vertex count exceeds/);
  });
});

describe("MhrTopologyClient", () => {
  it("loads topology once through the configured endpoint", async () => {
    const fetchImpl = async (input: RequestInfo | URL) => {
      expect(String(input)).toBe("http://localhost:8892/api/v1/topology");
      return new Response(JSON.stringify(topology()), { status: 200 });
    };
    const client = new MhrTopologyClient({ endpoint: "http://localhost:8892/api/v1/topology", fetchImpl });
    const geometry = await client.load();
    expect(geometry.getIndex()?.count).toBe(3);
    geometry.dispose();
  });

  it("surfaces service errors without manufacturing a geometry", async () => {
    const fetchImpl = async () => new Response("not ready", { status: 503 });
    const client = new MhrTopologyClient({ fetchImpl });
    await expect(client.load()).rejects.toThrow(/HTTP 503/);
  });
});

describe("verifyMhrGeometryTopology", () => {
  it("accepts an external indexed geometry with exact MHR topology", () => {
    const candidate = createMhrBufferGeometry(topology([0, 1, 2]));
    const result = verifyMhrGeometryTopology(candidate, topology([0, 1, 2]));
    expect(result).toEqual({ vertexCount: 3, triangleCount: 1, indexCount: 3 });
    expect(candidate.userData.mhrTopology.vertexCount).toBe(3);
    candidate.dispose();
  });

  it("rejects same-size geometry with a different triangle index order", () => {
    const candidate = createMhrBufferGeometry(topology([0, 2, 1]));
    expect(() => verifyMhrGeometryTopology(candidate, topology([0, 1, 2])))
      .toThrow(/triangle index order differs/);
    candidate.dispose();
  });

  it("rejects non-indexed geometry and vertex-count mismatches", () => {
    const nonIndexed = new THREE.BufferGeometry();
    nonIndexed.setAttribute("position", new THREE.BufferAttribute(new Float32Array(9), 3));
    expect(() => verifyMhrGeometryTopology(nonIndexed, topology())).toThrow(/index buffer/);
    nonIndexed.dispose();
  });
});

describe("updateMhrGeometryAfterTopologyCheck", () => {
  it("verifies exact topology before applying the deformation payload", () => {
    const geometry = createMhrBufferGeometry(topology([0, 1, 2]));
    const bytes = new ArrayBuffer(36);
    const view = new DataView(bytes);
    [0, 0, 0, 1, 0, 0, 0, 1, 0].forEach((value, index) => view.setFloat32(index * 4, value, true));
    const binary = Array.from(new Uint8Array(bytes), (value) => String.fromCharCode(value)).join("");
    const result = updateMhrGeometryAfterTopologyCheck(geometry, topology([0, 1, 2]), {
      vertex_count: 3, vertices: btoa(binary), coordinate_units: "meters", components_per_vertex: 3
    }, { vertexCorrespondence: "independently-verified" });
    expect(result).toEqual({ vertexCount: 3, updatedExistingAttribute: true });
    expect(Array.from(geometry.getAttribute("position").array)).toEqual([0, 0, 0, 1, 0, 0, 0, 1, 0]);
    geometry.dispose();
  });

  it("rejects topology mismatch before modifying vertex positions", () => {
    const geometry = createMhrBufferGeometry(topology([0, 2, 1]));
    const before = Array.from(geometry.getAttribute("position").array);
    expect(() => updateMhrGeometryAfterTopologyCheck(geometry, topology([0, 1, 2]), {
      vertex_count: 3, vertices: "", coordinate_units: "meters", components_per_vertex: 3
    }, { vertexCorrespondence: "independently-verified" })).toThrow(/triangle index order differs/);
    expect(Array.from(geometry.getAttribute("position").array)).toEqual(before);
    geometry.dispose();
  });

  it("calls the default fetch implementation with the global receiver", async () => {
    const nativeFetch = vi.fn(function (this: typeof globalThis) {
      expect(this).toBe(globalThis);
      return Promise.resolve(new Response(JSON.stringify(topology()), { status: 200 }));
    });
    vi.stubGlobal("fetch", nativeFetch);
    try {
      await new MhrTopologyClient().load();
      expect(nativeFetch).toHaveBeenCalledOnce();
    } finally {
      vi.unstubAllGlobals();
    }
  });
});
