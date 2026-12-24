import * as THREE from "three";
import { describe, expect, it, vi } from "vitest";
import { GltfHumanModelAdapter, type PoseSnapshot } from "./human-model-adapter";

const coordinateSystem = {
  units: "meters" as const,
  upAxis: "+Y" as const,
  handedness: "right" as const
};

function makeSnapshot(joints: PoseSnapshot["joints"]): PoseSnapshot {
  return {
    schemaVersion: 1,
    timestampMs: 1_700_000_000_000,
    coordinateSystem,
    joints
  };
}

describe("GltfHumanModelAdapter", () => {
  it("discovers bones and applies meter-based local positions through model scale", () => {
    const root = new THREE.Object3D();
    root.scale.setScalar(2);
    const hip = new THREE.Bone();
    hip.name = "Hip";
    root.add(hip);
    const adapter = new GltfHumanModelAdapter(root, [], 2);

    const result = adapter.setPose(makeSnapshot({
      Hip: { position: [1, 2, 3] }
    }));

    expect(adapter.inventory.bones).toContain("Hip");
    expect(result).toEqual({ applied: ["Hip"], missing: [] });
    expect(hip.position.toArray()).toEqual([0.5, 1, 1.5]);
    adapter.dispose();
  });

  it("validates the full pose before mutating any bone", () => {
    const root = new THREE.Object3D();
    const hip = new THREE.Bone();
    hip.name = "Hip";
    const spine = new THREE.Bone();
    spine.name = "Spine";
    root.add(hip, spine);
    const adapter = new GltfHumanModelAdapter(root, []);
    hip.position.set(9, 8, 7);

    const invalid = makeSnapshot({
      Hip: { position: [1, 2, 3] },
      Spine: { quaternion: [0, 0, 0, 0] }
    });

    expect(() => adapter.setPose(invalid)).toThrow(/non-zero values/);
    expect(hip.position.toArray()).toEqual([9, 8, 7]);
    adapter.dispose();
  });

  it("reports missing bones without applying them", () => {
    const adapter = new GltfHumanModelAdapter(new THREE.Object3D(), []);
    const result = adapter.setPose(makeSnapshot({
      NonexistentJoint: { quaternion: [0, 0, 0, 1] }
    }));

    expect(result).toEqual({ applied: [], missing: ["NonexistentJoint"] });
    adapter.dispose();
  });

  it("rejects non-meter or unsupported pose coordinate systems", () => {
    const adapter = new GltfHumanModelAdapter(new THREE.Object3D(), []);
    const invalid = {
      ...makeSnapshot({}),
      coordinateSystem: {
        units: "centimeters",
        upAxis: "+Y",
        handedness: "right"
      }
    } as unknown as PoseSnapshot;

    expect(() => adapter.setPose(invalid)).toThrow(/Unsupported pose snapshot/);
    adapter.dispose();
  });

  it("preserves signed morph coefficients and reports unknown names", () => {
    const root = new THREE.Object3D();
    const face = new THREE.Mesh(new THREE.BufferGeometry(), new THREE.MeshBasicMaterial());
    face.name = "Face";
    face.morphTargetDictionary = { smile: 0 };
    face.morphTargetInfluences = [0];
    root.add(face);
    const adapter = new GltfHumanModelAdapter(root, []);

    const result = adapter.setExpression({ smile: -1.4, missingMorph: 0.3 });

    expect(face.morphTargetInfluences?.[0]).toBe(-1.4);
    expect(result.applied).toEqual(["Face:smile"]);
    expect(result.missing).toEqual(["missingMorph"]);
    expect(() => adapter.setExpression({ smile: 0.2, invalid: Number.NaN })).toThrow(/must be finite/);
    expect(face.morphTargetInfluences?.[0]).toBe(-1.4);
    adapter.dispose();
  });

  it("emits the real finished event for a one-shot animation", () => {
    const root = new THREE.Object3D();
    const clip = new THREE.AnimationClip("Wave", 0.25, [
      new THREE.VectorKeyframeTrack(".position", [0, 0.25], [0, 0, 0, 1, 0, 0])
    ]);
    const adapter = new GltfHumanModelAdapter(root, [clip]);
    const finished = vi.fn();
    adapter.setAnimationFinishedHandler(finished);

    expect(adapter.playAnimation("Wave", "once", 0)).toBe(true);
    adapter.update(0.3);

    expect(finished).toHaveBeenCalledTimes(1);
    expect(finished).toHaveBeenCalledWith("Wave");
    adapter.dispose();
  });

  it("does not forward a completion event from an interrupted old action", () => {
    const root = new THREE.Object3D();
    const gesture = new THREE.AnimationClip("Wave", 0.25, [
      new THREE.VectorKeyframeTrack(".position", [0, 0.25], [0, 0, 0, 1, 0, 0])
    ]);
    const idle = new THREE.AnimationClip("Idle", 1, [
      new THREE.VectorKeyframeTrack(".position", [0, 1], [0, 0, 0, 0, 0, 0])
    ]);
    const adapter = new GltfHumanModelAdapter(root, [gesture, idle]);
    const finished = vi.fn();
    adapter.setAnimationFinishedHandler(finished);

    adapter.playAnimation("Wave", "once", 0);
    adapter.update(0.1);
    adapter.playAnimation("Idle", "repeat", 0);
    adapter.update(0.3);

    expect(finished).not.toHaveBeenCalled();
    adapter.dispose();
  });

  it("returns false for an unknown clip rather than pretending it played", () => {
    const adapter = new GltfHumanModelAdapter(new THREE.Object3D(), []);
    expect(adapter.playAnimation("NotInAsset")).toBe(false);
    adapter.dispose();
  });
});
