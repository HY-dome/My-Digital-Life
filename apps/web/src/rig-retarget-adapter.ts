import type { HumanModelAdapter, PoseSnapshot } from "./human-model-adapter";
import { buildRetargetPose, type RigRetargetConfig } from "./rig-retargeter";

/**
 * Runs the approved rig retargeter and applies its local meter transforms to a
 * loaded GLTF adapter. The adapter remains responsible for model-native unit
 * conversion and for reporting target bones absent from the asset.
 */
export function applyRetargetedRigPose(
  adapter: HumanModelAdapter,
  config: RigRetargetConfig,
  timestampMs: number
): { applied: string[]; missing: string[] } {
  if (!adapter || typeof adapter.setPose !== "function") {
    throw new Error("A compatible human model adapter is required");
  }
  if (!Number.isFinite(timestampMs)) {
    throw new Error("Pose timestamp must be finite");
  }

  const retargeted = buildRetargetPose(config);
  const joints: PoseSnapshot["joints"] = {};
  for (const joint of retargeted) {
    joints[joint.name] = {
      position: joint.position,
      quaternion: joint.quaternion
    };
  }

  return adapter.setPose({
    schemaVersion: 1,
    timestampMs,
    coordinateSystem: {
      units: "meters",
      upAxis: "+Y",
      handedness: "right"
    },
    joints
  });
}
