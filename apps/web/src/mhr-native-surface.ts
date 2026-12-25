import * as THREE from "three";
import { MhrDeformClient, type MhrDeformRequest, type MhrDeformResponse } from "./mhr-deform-client";
import { MhrTopologyClient } from "./mhr-topology";
import { updateMhrVertexPositionsFromResponse } from "./mhr-vertex-buffer";

export type MhrNativeSurfaceState = "new" | "ready" | "paused" | "stopped" | "disposed";

/**
 * Owns a standalone native MHR surface. The topology is loaded once and each
 * explicit deform() call updates the same indexed geometry. It intentionally
 * does not create a timer, infer a GLTF retarget map, or apply a second skinning pass.
 */
export class MhrNativeSurfaceController {
  readonly mesh: THREE.Mesh<THREE.BufferGeometry, THREE.MeshStandardMaterial>;
  private currentState: MhrNativeSurfaceState = "new";
  private inFlight = false;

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
    if (this.currentState === "disposed" || options.signal?.aborted) {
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

  /** Performs exactly one deformation request; the caller controls cadence. */
  async deform(request: MhrDeformRequest, options: { signal?: AbortSignal } = {}): Promise<MhrDeformResponse | null> {
    if (this.currentState !== "ready") return null;
    if (this.inFlight) throw new Error("An MHR native surface request is already in flight");
    this.inFlight = true;
    try {
      const response = await this.deformClient.deform(request, options);
      if (this.currentState !== "ready" || options.signal?.aborted) return null;
      const topology = this.mesh.geometry.userData.mhrTopology as { vertexCount?: number } | undefined;
      if (!topology || topology.vertexCount !== response.vertex_count) {
        throw new Error("MHR deformation vertex count does not match the loaded native topology");
      }
      updateMhrVertexPositionsFromResponse(this.mesh.geometry, response);
      return response;
    } finally {
      this.inFlight = false;
    }
  }

  pause(): void {
    if (this.currentState !== "ready") return;
    this.currentState = "paused";
  }

  resume(): void {
    if (this.currentState !== "paused") return;
    this.currentState = "ready";
  }

  stop(): void {
    if (this.currentState === "disposed" || this.currentState === "new") return;
    this.currentState = "stopped";
    this.mesh.visible = false;
  }

  dispose(): void {
    if (this.currentState === "disposed") return;
    this.scene.remove(this.mesh);
    this.mesh.geometry.dispose();
    this.mesh.material.dispose();
    this.currentState = "disposed";
  }
}
