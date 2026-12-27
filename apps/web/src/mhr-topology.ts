import * as THREE from "three";
import { updateMhrVertexPositionsFromResponse, type MhrDeformVertexResponse, type MhrVertexUpdate } from "./mhr-vertex-buffer";

export type MhrTopologyResponse = {
  vertex_count: number;
  triangle_count: number;
  index_count: number;
  encoding: "base64-uint32-little-endian";
  indices: string;
};

export type MhrTopologyClientOptions = {
  endpoint?: string;
  maxVertexCount?: number;
  maxTriangleCount?: number;
  fetchImpl?: typeof fetch;
};

function decodeTopology(
  response: MhrTopologyResponse,
  maxVertexCount: number,
  maxTriangleCount: number
): { vertexCount: number; triangleCount: number; indices: Uint32Array } {
  if (!response || response.encoding !== "base64-uint32-little-endian" ||
      !Number.isSafeInteger(response.vertex_count) || response.vertex_count < 1 ||
      !Number.isSafeInteger(response.triangle_count) || response.triangle_count < 1 ||
      !Number.isSafeInteger(response.index_count) ||
      response.index_count !== response.triangle_count * 3 ||
      typeof response.indices !== "string" || !response.indices) {
    throw new Error("MHR topology response has invalid metadata");
  }
  if (response.vertex_count > maxVertexCount) {
    throw new Error(`MHR topology vertex count exceeds configured limit: ${response.vertex_count} > ${maxVertexCount}`);
  }
  if (response.triangle_count > maxTriangleCount) {
    throw new Error(`MHR topology triangle count exceeds configured limit: ${response.triangle_count} > ${maxTriangleCount}`);
  }
  const expectedBytes = response.index_count * Uint32Array.BYTES_PER_ELEMENT;
  if (!Number.isSafeInteger(expectedBytes)) {
    throw new Error("MHR topology byte length exceeds the safe integer range");
  }
  const expectedBase64Length = 4 * Math.ceil(expectedBytes / 3);
  if (response.indices.length !== expectedBase64Length) {
    throw new Error("MHR topology encoded byte length mismatch");
  }
  let binary: string;
  try {
    binary = atob(response.indices);
  } catch {
    throw new Error("MHR topology indices are not valid base64");
  }
  if (binary.length !== expectedBytes) {
    throw new Error("MHR topology decoded byte length mismatch");
  }
  const view = new DataView(new ArrayBuffer(expectedBytes));
  for (let i = 0; i < binary.length; i += 1) view.setUint8(i, binary.charCodeAt(i));
  const indices = new Uint32Array(response.index_count);
  for (let i = 0; i < indices.length; i += 1) {
    const index = view.getUint32(i * 4, true);
    if (index >= response.vertex_count) {
      throw new Error(`MHR topology index ${index} at offset ${i} exceeds vertex count ${response.vertex_count}`);
    }
    indices[i] = index;
  }
  return {
    vertexCount: response.vertex_count,
    triangleCount: response.triangle_count,
    indices
  };
}

/** Builds a standalone indexed geometry for MHR's already-deformed vertex output. */
export function createMhrBufferGeometry(
  response: MhrTopologyResponse,
  options: { maxVertexCount?: number; maxTriangleCount?: number } = {}
): THREE.BufferGeometry {
  const maxVertexCount = options.maxVertexCount ?? 1_000_000;
  const maxTriangleCount = options.maxTriangleCount ?? 2_000_000;
  if (!Number.isSafeInteger(maxVertexCount) || maxVertexCount < 1 ||
      !Number.isSafeInteger(maxTriangleCount) || maxTriangleCount < 1) {
    throw new Error("MHR topology limits must be positive safe integers");
  }
  const topology = decodeTopology(response, maxVertexCount, maxTriangleCount);
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute(
    "position",
    new THREE.BufferAttribute(new Float32Array(topology.vertexCount * 3), 3)
  );
  geometry.setIndex(new THREE.BufferAttribute(topology.indices, 1));
  geometry.userData.mhrTopology = {
    vertexCount: topology.vertexCount,
    triangleCount: topology.triangleCount,
    encoding: response.encoding
  };
  return geometry;
}

/** Fetches the fixed topology once; callers reuse the geometry for later deformations. */
export class MhrTopologyClient {
  private readonly endpoint: string;
  private readonly maxVertexCount: number;
  private readonly maxTriangleCount: number;
  private readonly fetchImpl: typeof fetch;

  constructor(options: MhrTopologyClientOptions = {}) {
    this.endpoint = options.endpoint ?? "http://127.0.0.1:8892/api/v1/topology";
    this.maxVertexCount = options.maxVertexCount ?? 1_000_000;
    this.maxTriangleCount = options.maxTriangleCount ?? 2_000_000;
    this.fetchImpl = options.fetchImpl ?? ((input, init) => globalThis.fetch(input, init));
    if (!Number.isSafeInteger(this.maxVertexCount) || this.maxVertexCount < 1 ||
        !Number.isSafeInteger(this.maxTriangleCount) || this.maxTriangleCount < 1) {
      throw new Error("MHR topology limits must be positive safe integers");
    }
  }

  async load(options: { signal?: AbortSignal } = {}): Promise<THREE.BufferGeometry> {
    const response = await this.fetchImpl(this.endpoint, {
      method: "GET",
      headers: { Accept: "application/json" },
      signal: options.signal
    });
    if (!response.ok) {
      const detail = await response.text().catch(() => "");
      throw new Error(`MHR topology request failed with HTTP ${response.status}${detail ? `: ${detail.slice(0, 300)}` : ""}`);
    }
    const data = await response.json() as MhrTopologyResponse;
    return createMhrBufferGeometry(data, {
      maxVertexCount: this.maxVertexCount,
      maxTriangleCount: this.maxTriangleCount
    });
  }
}

/**
 * Verifies mesh connectivity against MHR. This does not prove semantic vertex
 * ordering or coordinate/rest-pose compatibility; those need separate evidence.
 */
export function verifyMhrGeometryTopology(
  geometry: THREE.BufferGeometry,
  response: MhrTopologyResponse
): { vertexCount: number; triangleCount: number; indexCount: number } {
  if (!geometry || typeof geometry.getAttribute !== "function" ||
      typeof geometry.getIndex !== "function") {
    throw new Error("A Three.js BufferGeometry is required");
  }
  const topology = decodeTopology(response, 1_000_000, 2_000_000);
  const position = geometry.getAttribute("position");
  const index = geometry.getIndex();
  if (!position || position.itemSize !== 3 || position.count !== topology.vertexCount) {
    throw new Error("Candidate geometry vertex count does not match MHR topology");
  }
  if (!index || index.count !== topology.indices.length) {
    throw new Error("Candidate geometry index buffer does not match MHR topology");
  }
  for (let offset = 0; offset < topology.indices.length; offset += 1) {
    if (index.getX(offset) !== topology.indices[offset]) {
      throw new Error(`Candidate geometry triangle index order differs from MHR at index ${offset}`);
    }
  }
  geometry.userData.mhrTopology = {
    vertexCount: topology.vertexCount,
    triangleCount: topology.triangleCount,
    encoding: response.encoding
  };
  return {
    vertexCount: topology.vertexCount,
    triangleCount: topology.triangleCount,
    indexCount: topology.indices.length
  };
}


/** Checks exact mesh connectivity, then applies data only when vertex correspondence is independently established. */
export function updateMhrGeometryAfterTopologyCheck(
  geometry: THREE.BufferGeometry,
  topologyResponse: MhrTopologyResponse,
  deformResponse: MhrDeformVertexResponse,
  compatibility: { vertexCorrespondence: "independently-verified" }
): MhrVertexUpdate {
  if (!compatibility || compatibility.vertexCorrespondence !== "independently-verified") {
    throw new Error("External MHR geometry requires independently verified vertex correspondence");
  }
  verifyMhrGeometryTopology(geometry, topologyResponse);
  if (deformResponse.vertex_count !== topologyResponse.vertex_count) {
    throw new Error("MHR deformation vertex count does not match verified topology");
  }
  return updateMhrVertexPositionsFromResponse(geometry, deformResponse);
}
