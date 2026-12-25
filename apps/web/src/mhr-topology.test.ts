import { describe, expect, it } from "vitest";
import { createMhrBufferGeometry, MhrTopologyClient, type MhrTopologyResponse } from "./mhr-topology";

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
