import { mhrGlobalSkeletonToLocal, type MhrGlobalSkeleton } from "./mhr-skeleton-transforms";
import { MhrRigFrameIngestor, type MhrRigIngestResult } from "./mhr-rig-frame-ingestor";

export type MhrDeformRequest = {
  identity_coeffs: number[];
  model_parameters: number[];
  face_expr_coeffs: number[];
};

export type MhrDeformResponse = {
  coordinate_units: "meters";
  vertex_count: number;
  components_per_vertex: 3;
  encoding: "base64-float32-little-endian";
  vertices: string;
  skeleton: MhrGlobalSkeleton;
};

export type MhrDeformClientOptions = {
  endpoint?: string;
  timeoutMs?: number;
  /** Maximum accepted vertices per response, checked before decoding the payload. */
  maxVertexCount?: number;
  fetchImpl?: typeof fetch;
};

export type MhrFrameRequestResult =
  | { accepted: true; sequence: number; bufferedFrames: number; vertexPayload: MhrDeformResponse }
  | { accepted: false; reason: string; detail?: string };

function validateRequest(request: MhrDeformRequest): void {
  const fields: [keyof MhrDeformRequest, number][] = [
    ["identity_coeffs", 45], ["model_parameters", 204], ["face_expr_coeffs", 72]
  ];
  for (const [field, length] of fields) {
    const values = request?.[field];
    if (!Array.isArray(values) || values.length !== length || !values.every(Number.isFinite)) {
      throw new Error(`MHR ${field} must contain exactly ${length} finite numbers`);
    }
  }
}

function validateResponse(value: unknown, maxVertexCount: number): MhrDeformResponse {
  if (!value || typeof value !== "object") throw new Error("MHR response must be an object");
  const data = value as Record<string, unknown>;
  if (data.coordinate_units !== "meters" || data.components_per_vertex !== 3 ||
      data.encoding !== "base64-float32-little-endian" ||
      !Number.isSafeInteger(data.vertex_count) || (data.vertex_count as number) <= 0 ||
      typeof data.vertices !== "string" || !data.vertices) {
    throw new Error("MHR response has invalid vertex metadata");
  }
  if ((data.vertex_count as number) > maxVertexCount) {
    throw new Error(`MHR response vertex count exceeds configured limit: ${data.vertex_count} > ${maxVertexCount}`);
  }
  const expectedBytes = (data.vertex_count as number) * 3 * Float32Array.BYTES_PER_ELEMENT;
  if (!Number.isSafeInteger(expectedBytes)) {
    throw new Error("MHR response vertex byte length exceeds the safe integer range");
  }
  const expectedBase64Length = 4 * Math.ceil(expectedBytes / 3);
  if ((data.vertices as string).length !== expectedBase64Length) {
    throw new Error(`MHR response encoded vertex payload length mismatch: expected ${expectedBase64Length}, received ${(data.vertices as string).length}`);
  }
  let vertexBytes: string;
  try {
    vertexBytes = atob(data.vertices as string);
  } catch {
    throw new Error("MHR response vertices are not valid base64");
  }
  if (vertexBytes.length !== expectedBytes) {
    throw new Error(`MHR response vertex byte length mismatch: expected ${expectedBytes}, received ${vertexBytes.length}`);
  }
  const vertexView = new DataView(new ArrayBuffer(expectedBytes));
  for (let i = 0; i < vertexBytes.length; i += 1) vertexView.setUint8(i, vertexBytes.charCodeAt(i));
  for (let i = 0; i < expectedBytes / 4; i += 1) {
    if (!Number.isFinite(vertexView.getFloat32(i * 4, true))) {
      throw new Error(`MHR response contains a non-finite vertex component at index ${i}`);
    }
  }
  if (!data.skeleton || typeof data.skeleton !== "object") {
    throw new Error("MHR response is missing its skeleton");
  }
  mhrGlobalSkeletonToLocal(data.skeleton as MhrGlobalSkeleton);
  return data as unknown as MhrDeformResponse;
}

/** One-shot HTTP inference client. It does not create a polling or streaming loop. */
export class MhrDeformClient {
  private readonly endpoint: string;
  private readonly timeoutMs: number;
  private readonly maxVertexCount: number;
  private readonly fetchImpl: typeof fetch;
  private sequence = 0;

  constructor(options: MhrDeformClientOptions = {}) {
    this.endpoint = options.endpoint ?? "http://127.0.0.1:8892/api/v1/deform";
    this.timeoutMs = options.timeoutMs ?? 30_000;
    this.maxVertexCount = options.maxVertexCount ?? 1_000_000;
    this.fetchImpl = options.fetchImpl ?? ((input, init) => globalThis.fetch(input, init));
    if (!Number.isFinite(this.timeoutMs) || this.timeoutMs <= 0) {
      throw new Error("MHR request timeout must be a positive finite number");
    }
    if (!Number.isSafeInteger(this.maxVertexCount) || this.maxVertexCount < 1) {
      throw new Error("MHR maxVertexCount must be a positive safe integer");
    }
  }

  async deform(request: MhrDeformRequest, options: { signal?: AbortSignal } = {}): Promise<MhrDeformResponse> {
    validateRequest(request);
    if (options.signal?.aborted) throw new DOMException("MHR request aborted", "AbortError");
    const controller = new AbortController();
    let timedOut = false;
    const abortFromCaller = () => controller.abort();
    options.signal?.addEventListener("abort", abortFromCaller, { once: true });
    const timeout = setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, this.timeoutMs);
    try {
      const response = await this.fetchImpl(this.endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json", "Accept": "application/json" },
        body: JSON.stringify(request),
        signal: controller.signal
      });
      if (!response.ok) {
        const detail = await response.text().catch(() => "");
        throw new Error(`MHR inference failed with HTTP ${response.status}${detail ? `: ${detail.slice(0, 300)}` : ""}`);
      }
      const payload = await response.json();
      if (controller.signal.aborted) {
        throw new DOMException("MHR request aborted", "AbortError");
      }
      return validateResponse(payload, this.maxVertexCount);
    } catch (error) {
      if (timedOut) throw new Error(`MHR inference request timed out after ${this.timeoutMs} ms`);
      throw error;
    } finally {
      clearTimeout(timeout);
      options.signal?.removeEventListener("abort", abortFromCaller);
    }
  }

  async requestAndIngest(
    request: MhrDeformRequest,
    ingestor: MhrRigFrameIngestor,
    timestampMs: number,
    options: { signal?: AbortSignal; beforeIngest?: (response: MhrDeformResponse) => void } = {}
  ): Promise<MhrFrameRequestResult> {
    if (!Number.isFinite(timestampMs)) throw new Error("MHR frame timestamp must be finite");
    if (ingestor.state !== "running") return { accepted: false, reason: "not-running" };
    const response = await this.deform(request, options);
    if (options.signal?.aborted) {
      throw new DOMException("MHR request aborted", "AbortError");
    }
    if (ingestor.state !== "running") return { accepted: false, reason: "not-running" };
    // Apply caller-verified geometry before the skeleton frame is committed.
    // If geometry validation fails, no pose frame is added to the buffer.
    options.beforeIngest?.(response);
    if (options.signal?.aborted) {
      throw new DOMException("MHR request aborted", "AbortError");
    }
    if (ingestor.state !== "running") return { accepted: false, reason: "not-running" };
    const nextSequence = this.sequence + 1;
    const result: MhrRigIngestResult = ingestor.ingest({
      sequence: nextSequence,
      timestampMs,
      skeleton: response.skeleton
    });
    if (!result.accepted) return { accepted: false, reason: result.reason, detail: result.detail };
    this.sequence = nextSequence;
    return { accepted: true, sequence: nextSequence, bufferedFrames: result.bufferedFrames, vertexPayload: response };
  }

  resetSequence(): void { this.sequence = 0; }
}
