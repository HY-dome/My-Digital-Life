import * as THREE from "three";
import { describe, expect, it } from "vitest";
import { updateMhrVertexPositions, updateMhrVertexPositionsFromResponse, type MhrVertexPayload } from "./mhr-vertex-buffer";
import { createMhrBufferGeometry, verifyMhrGeometryTopology, type MhrTopologyResponse } from "./mhr-topology";

function payload(values: number[]): MhrVertexPayload {
  const bytes = new ArrayBuffer(values.length * 4);
  const view = new DataView(bytes);
  values.forEach((value, index) => view.setFloat32(index * 4, value, true));
  const binary = Array.from(new Uint8Array(bytes), (value) => String.fromCharCode(value)).join("");
  return {
    vertex_count: values.length / 3,
    vertices_f32_le_base64: btoa(binary),
    coordinate_units: "meters",
    vertex_components: 3
  };
}

describe("updateMhrVertexPositions", () => {
  it("updates a verified position attribute in place and refreshes bounds", () => {
    const geometry = new THREE.BufferGeometry();
    const attribute = new THREE.BufferAttribute(new Float32Array(9), 3);
    geometry.setAttribute("position", attribute);

    const result = updateMhrVertexPositions(geometry, payload([1, 2, 3, -1, 0, 2, 0, 4, 1]));

    expect(result).toEqual({ vertexCount: 3, updatedExistingAttribute: true });
    expect(geometry.getAttribute("position")).toBe(attribute);
    expect(Array.from(attribute.array)).toEqual([1, 2, 3, -1, 0, 2, 0, 4, 1]);
    expect(geometry.boundingBox?.min.toArray()).toEqual([-1, 0, 1]);
    expect(geometry.boundingBox?.max.toArray()).toEqual([1, 4, 3]);
    expect(geometry.getAttribute("normal").count).toBe(3);
    expect(Array.from(geometry.getAttribute("normal").array).every(Number.isFinite)).toBe(true);
  });

  it("rejects a vertex count mismatch instead of corrupting unrelated topology", () => {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.BufferAttribute(new Float32Array(6), 3));
    expect(() => updateMhrVertexPositions(geometry, payload([0, 0, 0, 1, 1, 1, 2, 2, 2])))
      .toThrow(/topology-verified/);
  });

  it("rejects malformed byte lengths and non-finite vertices", () => {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.BufferAttribute(new Float32Array(3), 3));
    expect(() => updateMhrVertexPositions(geometry, {
      ...payload([0, 0, 0]),
      vertices_f32_le_base64: btoa("short")
    })).toThrow(/byte length mismatch/);
    expect(() => updateMhrVertexPositions(geometry, payload([Number.NaN, 0, 0])))
      .toThrow(/non-finite/);
  });

  it("rejects excessive vertex counts and encoded payloads before decoding", () => {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.BufferAttribute(new Float32Array(9), 3));
    expect(() => updateMhrVertexPositions(geometry, payload([0, 0, 0, 1, 1, 1, 2, 2, 2]), 2))
      .toThrow(/vertex count exceeds configured limit/);

    const oneVertex = new THREE.BufferGeometry();
    oneVertex.setAttribute("position", new THREE.BufferAttribute(new Float32Array(3), 3));
    expect(() => updateMhrVertexPositions(oneVertex, {
      ...payload([0, 0, 0]),
      vertices_f32_le_base64: "A".repeat(100_000)
    })).toThrow(/encoded byte length mismatch/);
  });

  it("rejects an invalid maximum vertex count", () => {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.BufferAttribute(new Float32Array(3), 3));
    expect(() => updateMhrVertexPositions(geometry, payload([0, 0, 0]), 0))
      .toThrow(/maxVertexCount/);
  });

  it("rejects unsupported units and invalid base64", () => {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.BufferAttribute(new Float32Array(3), 3));
    expect(() => updateMhrVertexPositions(geometry, {
      ...payload([0, 0, 0]), coordinate_units: "centimeters"
    } as unknown as MhrVertexPayload)).toThrow(/coordinate metadata/);
    expect(() => updateMhrVertexPositions(geometry, {
      ...payload([0, 0, 0]), vertices_f32_le_base64: "%%%%%%%%%%%%%%%%"
    })).toThrow(/valid base64/);
  });
});

describe("updateMhrVertexPositionsFromResponse", () => {
  it("adapts the runtime HTTP response shape without weakening topology checks", () => {
    const geometry = new THREE.BufferGeometry();
    const attribute = new THREE.BufferAttribute(new Float32Array(3), 3);
    geometry.setAttribute("position", attribute);
    const bytes = new ArrayBuffer(12);
    const view = new DataView(bytes);
    [0.25, 0.5, 0.75].forEach((value, index) => view.setFloat32(index * 4, value, true));
    const binary = Array.from(new Uint8Array(bytes), (value) => String.fromCharCode(value)).join("");
    const response = {
      vertex_count: 1, vertices: btoa(binary),
      coordinate_units: "meters" as const, components_per_vertex: 3 as const
    };
    expect(updateMhrVertexPositionsFromResponse(geometry, response))
      .toEqual({ vertexCount: 1, updatedExistingAttribute: true });
    expect(Array.from(attribute.array)).toEqual([0.25, 0.5, 0.75]);
  });
});

describe("MHR topology and deformation integration", () => {
  it("applies MHR vertices to a geometry built from the exact runtime topology", () => {
    const indices = [0, 1, 2];
    const indexBytes = new ArrayBuffer(indices.length * 4);
    const indexView = new DataView(indexBytes);
    indices.forEach((value, index) => indexView.setUint32(index * 4, value, true));
    const indexBinary = Array.from(new Uint8Array(indexBytes), (value) => String.fromCharCode(value)).join("");
    const topology: MhrTopologyResponse = {
      vertex_count: 3, triangle_count: 1, index_count: 3,
      encoding: "base64-uint32-little-endian", indices: btoa(indexBinary)
    };
    const geometry = createMhrBufferGeometry(topology);
    expect(verifyMhrGeometryTopology(geometry, topology)).toEqual({
      vertexCount: 3, triangleCount: 1, indexCount: 3
    });
    const result = updateMhrVertexPositions(
      geometry,
      payload([0, 0, 0, 1, 0, 0, 0, 1, 0])
    );
    expect(result).toEqual({ vertexCount: 3, updatedExistingAttribute: true });
    expect(Array.from(geometry.getIndex()!.array)).toEqual(indices);
    expect(Array.from(geometry.getAttribute("position").array)).toEqual([0, 0, 0, 1, 0, 0, 0, 1, 0]);
    expect(geometry.getAttribute("normal").count).toBe(3);
    geometry.dispose();
  });
});
