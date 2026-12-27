import * as THREE from "three";

export type MhrVertexPayload = {
  vertex_count: number;
  vertices_f32_le_base64: string;
  coordinate_units: "meters";
  vertex_components: 3;
};

export type MhrVertexUpdate = {
  vertexCount: number;
  updatedExistingAttribute: boolean;
};

/**
 * Decode MHR's little-endian float32 XYZ payload and update a geometry whose
 * vertex ordering/topology is already known to match the MHR output.
 *
 * This deliberately refuses to attach MHR vertices to an arbitrary GLB mesh:
 * equal vertex counts alone do not prove matching topology or vertex order.
 */
export function updateMhrVertexPositions(
  geometry: THREE.BufferGeometry,
  payload: MhrVertexPayload,
  maxVertexCount = 1_000_000
): MhrVertexUpdate {
  if (!Number.isSafeInteger(maxVertexCount) || maxVertexCount < 1) {
    throw new Error("MHR maxVertexCount must be a positive safe integer");
  }
  if (!payload || !Number.isSafeInteger(payload.vertex_count) || payload.vertex_count <= 0) {
    throw new Error("MHR vertex_count must be a positive integer");
  }
  if (payload.coordinate_units !== "meters" || payload.vertex_components !== 3) {
    throw new Error("Unsupported MHR vertex coordinate metadata");
  }
  if (typeof payload.vertices_f32_le_base64 !== "string" || !payload.vertices_f32_le_base64) {
    throw new Error("MHR vertex payload must contain base64 data");
  }

  if (payload.vertex_count > maxVertexCount) {
    throw new Error(`MHR vertex count exceeds configured limit: ${payload.vertex_count} > ${maxVertexCount}`);
  }

  const position = geometry.getAttribute("position");
  if (!position || position.count !== payload.vertex_count || position.itemSize !== 3) {
    throw new Error("Target geometry must have a matching, topology-verified XYZ position attribute");
  }

  const expectedBytes = payload.vertex_count * 3 * Float32Array.BYTES_PER_ELEMENT;
  if (!Number.isSafeInteger(expectedBytes)) {
    throw new Error("MHR vertex payload byte length exceeds the safe integer range");
  }
  const expectedBase64Length = 4 * Math.ceil(expectedBytes / 3);
  if (payload.vertices_f32_le_base64.length !== expectedBase64Length) {
    throw new Error(`MHR vertex payload encoded byte length mismatch: expected ${expectedBase64Length}, received ${payload.vertices_f32_le_base64.length}`);
  }

  let binary: string;
  try {
    binary = atob(payload.vertices_f32_le_base64);
  } catch {
    throw new Error("MHR vertex payload is not valid base64");
  }
  if (binary.length !== expectedBytes) {
    throw new Error(`MHR vertex payload byte length mismatch: expected ${expectedBytes}, received ${binary.length}`);
  }

  const values = new Float32Array(payload.vertex_count * 3);
  const view = new DataView(new ArrayBuffer(expectedBytes));
  for (let i = 0; i < binary.length; i += 1) {
    view.setUint8(i, binary.charCodeAt(i));
  }
  for (let i = 0; i < values.length; i += 1) {
    const value = view.getFloat32(i * 4, true);
    if (!Number.isFinite(value)) {
      throw new Error(`MHR vertex payload contains a non-finite value at component ${i}`);
    }
    values[i] = value;
  }

  const target = position as THREE.BufferAttribute;
  if (target.array instanceof Float32Array && target.array.length === values.length) {
    target.array.set(values);
    target.needsUpdate = true;
  } else {
    geometry.setAttribute("position", new THREE.BufferAttribute(values, 3));
  }
  // The deformed positions invalidate shading normals as well as bounds.
  geometry.computeVertexNormals();
  geometry.computeBoundingBox();
  geometry.computeBoundingSphere();

  return {
    vertexCount: payload.vertex_count,
    updatedExistingAttribute: target.array instanceof Float32Array && target.array.length === values.length
  };
}
export type MhrDeformVertexResponse = {
  vertex_count: number;
  vertices: string;
  coordinate_units: "meters";
  components_per_vertex: 3;
};

/** Adapter for the HTTP deform response; caller must verify MHR topology/order. */
export function updateMhrVertexPositionsFromResponse(
  geometry: THREE.BufferGeometry,
  response: MhrDeformVertexResponse,
  maxVertexCount = 1_000_000
): MhrVertexUpdate {
  return updateMhrVertexPositions(geometry, {
    vertex_count: response.vertex_count,
    vertices_f32_le_base64: response.vertices,
    coordinate_units: response.coordinate_units,
    vertex_components: response.components_per_vertex
  }, maxVertexCount);
}
