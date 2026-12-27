import * as THREE from "three";
import { MhrDeformClient, type MhrDeformRequest, type MhrDeformResponse } from "./mhr-deform-client";
import { MhrTopologyClient } from "./mhr-topology";
import { updateMhrVertexPositionsFromResponse } from "./mhr-vertex-buffer";

export type MhrNativeSurfaceState = "new" | "ready" | "paused" | "stopped" | "disposed";

/**
 * Owns the native MHR surface and enforces the final deformation safety gate.
 * PAUSE and STOP abort an in-flight request; a response that arrives after a
 * state transition is never applied to the visible geometry.
 */
export class MhrNativeSurfaceController {
  readonly mesh: THREE.Mesh<THREE.BufferGeometry, THREE.MeshStandardMaterial>;
  private currentState: MhrNativeSurfaceState = "new";
  private inFlightController: AbortController | null = null;

  constructor(
    readonly scene: THREE.Scene,
    private readonly topologyClient: Pick<MhrTopologyClient, "load"> = new MhrTopologyClient(),
    private readonly deformClient: Pick<MhrDeformClient, "deform"> = new MhrDeformClient(),
    material = new THREE.MeshStandardMaterial({
      color: 0xb7c6d6,
      metalness: 0.08,
      roughness: 0.72
    })
  ) {
    this.mesh = new THREE.Mesh(new THREE.BufferGeometry(), material);
    this.mesh.name = "MHR_NATIVE_DEFORMED_SURFACE";
    this.mesh.castShadow = true;
    this.mesh.receiveShadow = true;
    this.mesh.visible = false;
  }

  get state(): MhrNativeSurfaceState {
    return this.currentState;
  }

  async initialize(options: { signal?: AbortSignal } = {}): Promise<void> {
    if (this.currentState === "disposed") throw new Error("MHR surface controller is disposed");
    if (this.currentState === "ready" || this.currentState === "paused") return;
    if (this.currentState === "stopped") throw new Error("MHR surface controller is stopped");
    const geometry = await this.topologyClient.load(options);
    if (this.state === "disposed" || options.signal?.aborted) {
      geometry.dispose();
      throw new DOMException("MHR surface initialization aborted", "AbortError");
    }
    const previous = this.mesh.geometry;
    this.mesh.geometry = geometry;
    previous.dispose();
    this.mesh.visible = true;
    this.scene.add(this.mesh);
    this.currentState = "ready";
  }

  /** Performs one deformation only while the surface is in the ready state. */
  async deform(request: MhrDeformRequest, options: { signal?: AbortSignal } = {}): Promise<MhrDeformResponse | null> {
    if (this.currentState !== "ready") return null;
    if (this.inFlightController && !this.inFlightController.signal.aborted) {
      throw new Error("An MHR native surface request is already in flight");
    }
    // An aborted request may still be unwinding; it cannot apply a late response.
    if (this.inFlightController?.signal.aborted) this.inFlightController = null;
    if (options.signal?.aborted) return null;

    const requestController = new AbortController();
    this.inFlightController = requestController;
    const abortFromCaller = () => requestController.abort(options.signal?.reason);
    options.signal?.addEventListener("abort", abortFromCaller, { once: true });
    if (options.signal?.aborted) abortFromCaller();

    try {
      const response = await this.deformClient.deform(request, { signal: requestController.signal });
      if (this.currentState !== "ready" || requestController.signal.aborted) return null;
      const topology = this.mesh.geometry.userData.mhrTopology as {
        vertexCount?: number; triangleCount?: number; encoding?: string
      } | undefined;
      const position = this.mesh.geometry.getAttribute("position");
      const index = this.mesh.geometry.getIndex();
      if (!topology || topology.encoding !== "base64-uint32-little-endian" ||
          !Number.isSafeInteger(topology.vertexCount) ||
          topology.vertexCount !== response.vertex_count ||
          typeof topology.triangleCount !== "number" ||
          !Number.isSafeInteger(topology.triangleCount) || !index ||
          index.count !== topology.triangleCount * 3 ||
          !position || position.itemSize !== 3 || position.count !== topology.vertexCount) {
        throw new Error("MHR deformation geometry does not match the loaded native topology");
      }
      updateMhrVertexPositionsFromResponse(this.mesh.geometry, response);
      return response;
    } finally {
      options.signal?.removeEventListener("abort", abortFromCaller);
      if (this.inFlightController === requestController) this.inFlightController = null;
    }
  }

  pause(): void {
    if (this.currentState !== "ready") return;
    this.currentState = "paused";
    this.inFlightController?.abort(new DOMException("MHR surface paused", "AbortError"));
  }

  resume(): void {
    if (this.currentState !== "paused") return;
    this.currentState = "ready";
  }

  /** Emergency stop is terminal until reset() is explicitly invoked. */
  stop(): void {
    if (this.currentState === "disposed" || this.currentState === "new" || this.currentState === "stopped") return;
    this.currentState = "stopped";
    this.inFlightController?.abort(new DOMException("MHR surface stopped", "AbortError"));
    this.mesh.visible = false;
  }

  /** Reset is the only operation that reopens a stopped surface. */
  reset(): void {
    if (this.currentState !== "stopped" && this.currentState !== "paused") return;
    this.inFlightController?.abort(new DOMException("MHR surface reset", "AbortError"));
    this.inFlightController = null;
    this.currentState = "ready";
    this.mesh.visible = true;
  }

  dispose(): void {
    if (this.currentState === "disposed") return;
    this.inFlightController?.abort(new DOMException("MHR surface disposed", "AbortError"));
    this.inFlightController = null;
    this.scene.remove(this.mesh);
    this.mesh.geometry.dispose();
    this.mesh.material.dispose();
    this.currentState = "disposed";
  }
}
