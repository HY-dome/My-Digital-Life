import type { HumanModelAdapter } from "./human-model-adapter";
import type { MhrRigRuntimeController } from "./mhr-rig-runtime-controller";

/**
 * Advances the GLTF animation mixer first, then overlays the timestamped
 * retargeted rig pose. The timestamp must share the incoming MHR frame clock.
 */
export function advanceHumanViewportFrame(
  adapter: HumanModelAdapter | null,
  runtimeController: MhrRigRuntimeController | null,
  deltaSeconds: number,
  timestampMs: number
): void {
  if (!adapter) return;
  adapter.update(deltaSeconds);
  runtimeController?.apply(timestampMs);
}
