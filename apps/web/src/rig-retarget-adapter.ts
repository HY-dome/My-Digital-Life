import type { HumanModelAdapter, PoseSnapshot } from "./human-model-adapter";
import { buildRetargetPose, type RigRetargetConfig } from "./rig-retargeter";
import type { TimestampedRigPoseBuffer } from "./timestamped-rig-pose-buffer";
import type { RigPosePlaybackController } from "./rig-pose-playback-controller";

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


/**
 * Samples a timestamped source-rig buffer and applies the retargeted pose.
 * Returns null when the buffer cannot provide a safe sample (startup, gap,
 * or extrapolation); it never reuses a stale pose implicitly.
 */
export function applyBufferedRetargetedRigPose(
  adapter: HumanModelAdapter,
  config: RigRetargetConfig,
  buffer: TimestampedRigPoseBuffer,
  renderTimestampMs: number
): { applied: string[]; missing: string[] } | null {
  if (!buffer || typeof buffer.sample !== "function") {
    throw new Error("A timestamped rig pose buffer is required");
  }
  const sample = buffer.sample(renderTimestampMs);
  if (!sample) return null;
  return applyRetargetedRigPose(
    adapter,
    { ...config, sourceCurrent: sample.skeleton },
    sample.timestampMs
  );
}


/**
 * Samples the playback state machine and applies its current source pose.
 * PAUSE re-applies the held sample; STOP and unavailable samples leave the
 * model untouched. The caller still owns the render loop and clock domain.
 */
export function applyPlaybackRetargetedRigPose(
  adapter: HumanModelAdapter,
  config: RigRetargetConfig,
  playback: RigPosePlaybackController,
  nowTimestampMs: number
): { applied: string[]; missing: string[] } | null {
  if (!playback || typeof playback.sample !== "function") {
    throw new Error("A rig pose playback controller is required");
  }
  const sample = playback.sample(nowTimestampMs);
  if (!sample) return null;
  return applyRetargetedRigPose(
    adapter,
    { ...config, sourceCurrent: sample.skeleton },
    sample.timestampMs
  );
}
