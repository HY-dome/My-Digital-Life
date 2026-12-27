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

/** Applies safety commands to both animation and the optional MHR runtime. */
export function applyHumanViewportSafetyCommand(
  adapter: HumanModelAdapter | null,
  runtimeController: MhrRigRuntimeController | null,
  action: string
): boolean {
  if (!adapter) return false;
  if (action === "PAUSE") {
    adapter.setTimeScale(0);
    runtimeController?.pause();
    return true;
  }
  if (action === "STOP") {
    adapter.stopAnimation();
    runtimeController?.stop();
    return true;
  }
  return false;
}
