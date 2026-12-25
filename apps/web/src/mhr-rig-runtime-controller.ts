import type { HumanModelAdapter } from "./human-model-adapter";
import { MhrDeformClient, type MhrDeformRequest, type MhrDeformResponse, type MhrFrameRequestResult } from "./mhr-deform-client";
import type { MhrRigFrameIngestor } from "./mhr-rig-frame-ingestor";
import { RigPosePlaybackController } from "./rig-pose-playback-controller";
import { applyPlaybackRetargetedRigPose } from "./rig-retarget-adapter";
import type { RigRetargetConfig } from "./rig-retargeter";

/**
 * Explicit, caller-driven bridge between one-shot MHR inference and a GLTF rig.
 * It deliberately owns no timer, network loop, model assets, or inferred mapping.
 * A reviewed retarget config and caller-supplied coefficient vectors are required.
 */
export class MhrRigRuntimeController {
  private activeRequest: AbortController | null = null;
  private generation = 0;

  constructor(
    readonly client: MhrDeformClient,
    readonly ingestor: MhrRigFrameIngestor,
    readonly playback: RigPosePlaybackController,
    readonly adapter: HumanModelAdapter,
    readonly retargetConfig: Omit<RigRetargetConfig, "sourceCurrent">,
    /** Optional callback for a caller-verified MHR-topology geometry target. */
    readonly applyVertexPayload?: (response: MhrDeformResponse) => void
  ) {
    if (!client || !ingestor || !playback || !adapter || !retargetConfig) {
      throw new Error("MHR runtime controller requires client, ingestor, playback, adapter and reviewed retarget config");
    }
    if (playback.buffer !== ingestor.buffer) {
      throw new Error("MHR ingestor and playback controller must share the same pose buffer");
    }
    if (typeof adapter.setPose !== "function") {
      throw new Error("A compatible human model adapter is required");
    }
    if (!Array.isArray(retargetConfig.mappings) || retargetConfig.mappings.length === 0) {
      throw new Error("At least one explicitly reviewed joint mapping is required");
    }
  }

  get state(): "stopped" | "running" | "paused" {
    return this.ingestor.state;
  }

  start(): void {
    if (this.ingestor.state === "running") return;
    this.generation++;
    this.ingestor.start();
  }

  pause(): void {
    if (this.ingestor.state !== "running") return;
    this.generation++;
    this.activeRequest?.abort();
    this.activeRequest = null;
    this.ingestor.pause();
    this.playback.pause();
  }

  /** Performs exactly one inference request; callers decide when to request another frame. */
  async requestFrame(
    request: MhrDeformRequest,
    timestampMs: number
  ): Promise<MhrFrameRequestResult> {
    if (this.ingestor.state !== "running") {
      return { accepted: false, reason: "not-running" };
    }
    if (this.activeRequest) {
      return { accepted: false, reason: "request-in-flight" };
    }
    const generation = this.generation;
    const controller = new AbortController();
    this.activeRequest = controller;
    try {
      const result = await this.client.requestAndIngest(request, this.ingestor, timestampMs, {
        signal: controller.signal,
        beforeIngest: (payload) => this.applyVertexPayload?.(payload)
      });
      if (generation !== this.generation || this.ingestor.state !== "running") {
        return { accepted: false, reason: "lifecycle-changed" };
      }
      return result;
    } catch (error) {
      if (generation !== this.generation || this.ingestor.state !== "running") {
        return { accepted: false, reason: "lifecycle-changed" };
      }
      throw error;
    } finally {
      if (this.activeRequest === controller) this.activeRequest = null;
    }
  }

  play(): boolean {
    if (this.ingestor.state !== "running") return false;
    return this.playback.play();
  }

  /** Applies a sampled pose after the caller has advanced the model animation mixer. */
  apply(timestampMs: number): { applied: string[]; missing: string[] } | null {
    if (this.ingestor.state === "stopped" || this.playback.state === "stopped") return null;
    return applyPlaybackRetargetedRigPose(
      this.adapter,
      this.retargetConfig as RigRetargetConfig,
      this.playback,
      timestampMs
    );
  }

  /** STOP is terminal until start() is explicitly called; it aborts work and clears all buffered poses. */
  stop(): void {
    this.generation++;
    this.activeRequest?.abort();
    this.activeRequest = null;
    this.playback.stop();
    this.ingestor.stop();
  }
}
