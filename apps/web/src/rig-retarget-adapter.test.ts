import * as THREE from "three";
import { describe, expect, it } from "vitest";
import { GltfHumanModelAdapter } from "./human-model-adapter";
import { applyBufferedRetargetedRigPose, applyPlaybackRetargetedRigPose, applyRetargetedRigPose } from "./rig-retarget-adapter";
import { RigPosePlaybackController } from "./rig-pose-playback-controller";
import { TimestampedRigPoseBuffer } from "./timestamped-rig-pose-buffer";
import type { RigSkeleton } from "./rig-retargeter";

const joint = (name: string, parentIndex: number, position: [number, number, number],
  quaternion: [number, number, number, number] = [0, 0, 0, 1]) => ({
  name, parentIndex, position, quaternion, scale: [1, 1, 1] as [number, number, number]
});
const rig = (...joints: RigSkeleton["joints"]): RigSkeleton => ({ joints });

describe("applyRetargetedRigPose", () => {
  it("retargets approved local transforms into a loaded GLTF adapter", () => {
    const root = new THREE.Group();
    const pelvis = new THREE.Bone();
    pelvis.name = "pelvis";
    const upperArm = new THREE.Bone();
    upperArm.name = "upperArm";
    pelvis.add(upperArm);
    root.add(pelvis);
    const adapter = new GltfHumanModelAdapter(root, [], 2);

    const sourceRest = rig(
      joint("root", -1, [0, 0, 0]),
      joint("arm", 0, [0, 1, 0])
    );
    const sourceCurrent = rig(
      joint("root", -1, [0.5, 0, 0]),
      joint("arm", 0, [0, 1, 0], [0, 0, Math.SQRT1_2, Math.SQRT1_2])
    );
    const targetRest = rig(
      joint("pelvis", -1, [0, 0, 0]),
      joint("upperArm", 0, [0, 2, 0])
    );
    const result = applyRetargetedRigPose(adapter, {
      sourceRest,
      sourceCurrent,
      targetRest,
      sourceToTargetBasis: [0, 0, 0, 1],
      mappings: [
        { source: "root", target: "pelvis", translationScale: 1, allowTranslation: true },
        { source: "arm", target: "upperArm", translationScale: 1, allowTranslation: false }
      ]
    }, 1234);

    expect(result).toEqual({ applied: ["pelvis", "upperArm"], missing: [] });
    expect(pelvis.position.toArray()).toEqual([0.25, 0, 0]);
    expect(upperArm.position.toArray()).toEqual([0, 1, 0]);
    expect(upperArm.quaternion.z).toBeCloseTo(Math.SQRT1_2);
    adapter.dispose();
  });

  it("reports target bones missing from the loaded asset", () => {
    const adapter = new GltfHumanModelAdapter(new THREE.Group(), []);
    const source = rig(joint("root", -1, [0, 0, 0]));
    const result = applyRetargetedRigPose(adapter, {
      sourceRest: source,
      sourceCurrent: source,
      targetRest: rig(joint("pelvis", -1, [0, 0, 0])),
      sourceToTargetBasis: [0, 0, 0, 1],
      mappings: [{ source: "root", target: "pelvis", translationScale: 0, allowTranslation: false }]
    }, 1);
    expect(result).toEqual({ applied: [], missing: ["pelvis"] });
    adapter.dispose();
  });

  it("rejects invalid timestamps before applying a pose", () => {
    const adapter = new GltfHumanModelAdapter(new THREE.Group(), []);
    const source = rig(joint("root", -1, [0, 0, 0]));
    expect(() => applyRetargetedRigPose(adapter, {
      sourceRest: source,
      sourceCurrent: source,
      targetRest: rig(joint("pelvis", -1, [0, 0, 0])),
      sourceToTargetBasis: [0, 0, 0, 1],
      mappings: [{ source: "root", target: "pelvis", translationScale: 0, allowTranslation: false }]
    }, Number.NaN)).toThrow(/timestamp/);
    adapter.dispose();
  });

  it("samples buffered source frames and applies the interpolated retargeted pose", () => {
    const root = new THREE.Group();
    const pelvis = new THREE.Bone();
    pelvis.name = "pelvis";
    root.add(pelvis);
    const adapter = new GltfHumanModelAdapter(root, []);
    const sourceRest = rig(joint("root", -1, [0, 0, 0]));
    const targetRest = rig(joint("pelvis", -1, [0, 0, 0]));
    const config = {
      sourceRest,
      sourceCurrent: sourceRest,
      targetRest,
      sourceToTargetBasis: [0, 0, 0, 1] as [number, number, number, number],
      mappings: [{ source: "root", target: "pelvis", translationScale: 1, allowTranslation: true }]
    };
    const buffer = new TimestampedRigPoseBuffer();
    buffer.push({ timestampMs: 0, skeleton: rig(joint("root", -1, [0, 0, 0])) });
    buffer.push({ timestampMs: 100, skeleton: rig(joint("root", -1, [1, 0, 0])) });

    expect(applyBufferedRetargetedRigPose(adapter, config, buffer, 50))
      .toEqual({ applied: ["pelvis"], missing: [] });
    expect(pelvis.position.x).toBeCloseTo(0.5);
    expect(applyBufferedRetargetedRigPose(adapter, config, buffer, 150)).toBeNull();
    adapter.dispose();
  });

  it("applies playback samples, holds during pause, and ignores stopped playback", () => {
    const root = new THREE.Group();
    const pelvis = new THREE.Bone();
    pelvis.name = "pelvis";
    root.add(pelvis);
    const adapter = new GltfHumanModelAdapter(root, []);
    const sourceRest = rig(joint("root", -1, [0, 0, 0]));
    const targetRest = rig(joint("pelvis", -1, [0, 0, 0]));
    const config = {
      sourceRest,
      sourceCurrent: sourceRest,
      targetRest,
      sourceToTargetBasis: [0, 0, 0, 1] as [number, number, number, number],
      mappings: [{ source: "root", target: "pelvis", translationScale: 1, allowTranslation: true }]
    };
    const playback = new RigPosePlaybackController(new TimestampedRigPoseBuffer(), 0);
    playback.push({ timestampMs: 0, skeleton: rig(joint("root", -1, [0, 0, 0])) });
    playback.push({ timestampMs: 100, skeleton: rig(joint("root", -1, [1, 0, 0])) });
    expect(playback.play()).toBe(true);

    expect(applyPlaybackRetargetedRigPose(adapter, config, playback, 40))
      .toEqual({ applied: ["pelvis"], missing: [] });
    expect(pelvis.position.x).toBeCloseTo(0.4);

    playback.pause();
    expect(applyPlaybackRetargetedRigPose(adapter, config, playback, 90))
      .toEqual({ applied: ["pelvis"], missing: [] });
    expect(pelvis.position.x).toBeCloseTo(0.4);

    playback.stop();
    expect(applyPlaybackRetargetedRigPose(adapter, config, playback, 95)).toBeNull();
    expect(pelvis.position.x).toBeCloseTo(0.4);
    adapter.dispose();
  });

});
