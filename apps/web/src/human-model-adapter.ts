import * as THREE from "three";

export type JointTransform = {
  position?: [number, number, number];
  quaternion?: [number, number, number, number];
};

export type PoseSnapshot = {
  schemaVersion: 1;
  timestampMs: number;
  coordinateSystem: {
    units: "meters";
    upAxis: "+Y";
    handedness: "right";
  };
  root?: JointTransform;
  joints: Record<string, JointTransform>;
};

export type HumanModelInventory = {
  bones: string[];
  meshes: string[];
  morphTargets: Record<string, string[]>;
  animationClips: Array<{ name: string; durationSeconds: number }>;
};

export interface HumanModelAdapter {
  readonly root: THREE.Object3D;
  readonly inventory: HumanModelInventory;
  playAnimation(name: string, loop?: "repeat" | "once", fadeSeconds?: number): boolean;
  setPose(snapshot: PoseSnapshot): { applied: string[]; missing: string[] };
  setExpression(weights: Record<string, number>): { applied: string[]; missing: string[] };
  setCameraTarget(target: THREE.Vector3): void;
  setTimeScale(scale: number): void;
  stopAnimation(): void;
  update(deltaSeconds: number): void;
  dispose(): void;
}

/**
 * Runtime adapter for a loaded glTF scene.
 *
 * Bone and morph names are discovered from the actual asset. No rig naming
 * convention is assumed; callers must use names from inventory or an explicit
 * retargeting manifest.
 */
export class GltfHumanModelAdapter implements HumanModelAdapter {
  readonly root: THREE.Object3D;
  readonly inventory: HumanModelInventory;
  private readonly mixer: THREE.AnimationMixer;
  private readonly clips: Map<string, THREE.AnimationClip>;
  private activeAction: THREE.AnimationAction | null = null;
  private readonly originalTransforms = new Map<string, {
    position: THREE.Vector3;
    quaternion: THREE.Quaternion;
  }>();

  constructor(root: THREE.Object3D, clips: THREE.AnimationClip[]) {
    this.root = root;
    this.mixer = new THREE.AnimationMixer(root);
    this.clips = new Map(clips.map((clip) => [clip.name, clip]));
    const bones: string[] = [];
    const meshes: string[] = [];
    const morphTargets: Record<string, string[]> = {};

    root.traverse((object) => {
      if ((object as THREE.Bone).isBone) {
        bones.push(object.name);
        this.originalTransforms.set(object.name, {
          position: object.position.clone(),
          quaternion: object.quaternion.clone()
        });
      }
      if ((object as THREE.Mesh).isMesh) {
        const mesh = object as THREE.Mesh;
        meshes.push(mesh.name || mesh.uuid);
        if (mesh.morphTargetDictionary) {
          morphTargets[mesh.name || mesh.uuid] = Object.keys(mesh.morphTargetDictionary);
        }
      }
    });

    this.inventory = {
      bones,
      meshes,
      morphTargets,
      animationClips: clips.map((clip) => ({
        name: clip.name,
        durationSeconds: clip.duration
      }))
    };
  }

  playAnimation(name: string, loop: "repeat" | "once" = "repeat", fadeSeconds = 0.18): boolean {
    const clip = this.clips.get(name);
    if (!clip) return false;
    const next = this.mixer.clipAction(clip);
    const previous = this.activeAction;
    next.reset();
    next.setLoop(loop === "once" ? THREE.LoopOnce : THREE.LoopRepeat, loop === "once" ? 1 : Infinity);
    next.clampWhenFinished = loop === "once";
    next.play();
    if (previous && previous !== next) {
      next.crossFadeFrom(previous, Math.max(0, fadeSeconds), false);
    } else {
      this.mixer.stopAllAction();
      next.reset().fadeIn(Math.max(0, fadeSeconds)).play();
    }
    this.activeAction = next;
    return true;
  }

  setPose(snapshot: PoseSnapshot): { applied: string[]; missing: string[] } {
    if (snapshot.schemaVersion !== 1 || snapshot.coordinateSystem.units !== "meters" ||
        snapshot.coordinateSystem.upAxis !== "+Y" || snapshot.coordinateSystem.handedness !== "right") {
      throw new Error("Unsupported pose snapshot schema or coordinate system");
    }
    const applied: string[] = [];
    const missing: string[] = [];
    const entries = Object.entries(snapshot.joints);
    for (const [name, transform] of entries) {
      const bone = this.root.getObjectByName(name);
      if (!bone || !(bone as THREE.Bone).isBone) {
        missing.push(name);
        continue;
      }
      if (transform.position) bone.position.fromArray(transform.position);
      if (transform.quaternion) bone.quaternion.fromArray(transform.quaternion).normalize();
      applied.push(name);
    }
    if (snapshot.root) {
      if (snapshot.root.position) this.root.position.fromArray(snapshot.root.position);
      if (snapshot.root.quaternion) this.root.quaternion.fromArray(snapshot.root.quaternion).normalize();
    }
    return { applied, missing };
  }

  setExpression(weights: Record<string, number>): { applied: string[]; missing: string[] } {
    const applied: string[] = [];
    const missing: string[] = [];
    this.root.traverse((object) => {
      const mesh = object as THREE.Mesh;
      if (!mesh.isMesh || !mesh.morphTargetDictionary || !mesh.morphTargetInfluences) return;
      for (const [name, rawWeight] of Object.entries(weights)) {
        const index = mesh.morphTargetDictionary[name];
        if (index === undefined) continue;
        mesh.morphTargetInfluences[index] = THREE.MathUtils.clamp(rawWeight, 0, 1);
        applied.push(`${mesh.name || mesh.uuid}:${name}`);
      }
    });
    for (const name of Object.keys(weights)) {
      if (!applied.some((item) => item.endsWith(`:${name}`))) missing.push(name);
    }
    return { applied, missing };
  }

  setCameraTarget(target: THREE.Vector3): void {
    // Camera ownership remains with the viewport; expose a validated target
    // point through the root's userData for the viewport controller.
    this.root.userData.cameraTarget = target.clone();
  }

  setTimeScale(scale: number): void {
    this.mixer.timeScale = Math.max(0, scale);
  }

  stopAnimation(): void {
    this.mixer.timeScale = 1;
    this.mixer.stopAllAction();
    this.activeAction = null;
  }

  update(deltaSeconds: number): void {
    this.mixer.update(Math.max(0, deltaSeconds));
  }

  dispose(): void {
    this.mixer.stopAllAction();
    this.activeAction = null;
    this.clips.clear();
    this.originalTransforms.clear();
  }
}
