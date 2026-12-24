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
  /**
   * Root translation is expressed in the viewport's world-space meters.
   * Joint translations are local meters and are converted to the GLB's
   * native units using modelToWorldScale before being applied.
   */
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
  setAnimationFinishedHandler(handler: ((clipName: string) => void) | null): void;
  setPose(snapshot: PoseSnapshot): { applied: string[]; missing: string[] } {
    if (!snapshot || snapshot.schemaVersion !== 1 ||
        !snapshot.coordinateSystem ||
        snapshot.coordinateSystem.units !== "meters" ||
        snapshot.coordinateSystem.upAxis !== "+Y" ||
        snapshot.coordinateSystem.handedness !== "right") {
      throw new Error("Unsupported pose snapshot schema or coordinate system");
    }
    if (!Number.isFinite(snapshot.timestampMs) || !snapshot.joints ||
        typeof snapshot.joints !== "object" || Array.isArray(snapshot.joints)) {
      throw new Error("Pose snapshot timestamp and joints must be valid");
    }

    const validateTransform = (name: string, transform: JointTransform): void => {
      if (!transform || typeof transform !== "object") {
        throw new Error(`Transform for "${name}" must be an object`);
      }
      if (transform.position !== undefined) {
        if (!Array.isArray(transform.position) || transform.position.length !== 3 ||
            !transform.position.every(Number.isFinite)) {
          throw new Error(`Joint position for "${name}" must contain three finite meter values`);
        }
      }
      if (transform.quaternion !== undefined) {
        if (!Array.isArray(transform.quaternion) || transform.quaternion.length !== 4 ||
            !transform.quaternion.every(Number.isFinite) ||
            Math.hypot(...transform.quaternion) < 1e-8) {
          throw new Error(`Joint quaternion for "${name}" must contain four finite, non-zero values`);
        }
      }
    };

    // Validate the complete snapshot before mutating any scene object.
    // A malformed later joint must not leave an earlier joint half-applied.
    for (const [name, transform] of Object.entries(snapshot.joints)) {
      validateTransform(name, transform);
    }
    if (snapshot.root) validateTransform("root", snapshot.root);

    const applied: string[] = [];
    const missing: string[] = [];
    for (const [name, transform] of Object.entries(snapshot.joints)) {
      const bone = this.root.getObjectByName(name);
      if (!bone || !(bone as THREE.Bone).isBone) {
        missing.push(name);
        continue;
      }
      if (transform.position) {
        const [x, y, z] = transform.position;
        bone.position.set(
          x / this.modelToWorldScale,
          y / this.modelToWorldScale,
          z / this.modelToWorldScale
        );
      }
      if (transform.quaternion) {
        bone.quaternion.fromArray(transform.quaternion).normalize();
      }
      applied.push(name);
    }

    if (snapshot.root) {
      if (snapshot.root.position) this.root.position.fromArray(snapshot.root.position);
      if (snapshot.root.quaternion) this.root.quaternion.fromArray(snapshot.root.quaternion).normalize();
    }
    return { applied, missing };
  }

  setExpression(weights: Record<string, number>): { applied: string[]; missing: string[] } {
    const entries = Object.entries(weights);
    for (const [name, weight] of entries) {
      if (!Number.isFinite(weight)) {
        throw new Error(`Morph weight for "${name}" must be finite`);
      }
    }

    const applied: string[] = [];
    const missing: string[] = [];
    this.root.traverse((object) => {
      const mesh = object as THREE.Mesh;
      if (!mesh.isMesh || !mesh.morphTargetDictionary || !mesh.morphTargetInfluences) return;
      for (const [name, rawWeight] of entries) {
        const index = mesh.morphTargetDictionary[name];
        if (index === undefined) continue;
        // glTF morph weights are finite scalar coefficients, not universally 0..1.
        // MHR exports signed facial coefficients and identity coefficients outside that interval.
        mesh.morphTargetInfluences[index] = rawWeight;
        applied.push(`${mesh.name || mesh.uuid}:${name}`);
      }
    });
    for (const [name] of entries) {
      if (!applied.some((item) => item.endsWith(`:${name}`))) missing.push(name);
    }
    return { applied, missing };
  }

  setCameraTarget(target: THREE.Vector3): void;
  setTimeScale(scale: number): void;
  stopAnimation(): void;
  update(deltaSeconds: number): void;
  dispose(): void;
}

/**
 * Runtime adapter for a loaded glTF scene.
 *
 * modelToWorldScale is the uniform scale applied to the GLB root by the
 * viewport. PoseSnapshot joint positions are supplied in meters and divided
 * by this value before they are written into model-native local coordinates.
 */
export class GltfHumanModelAdapter implements HumanModelAdapter {
  readonly root: THREE.Object3D;
  readonly inventory: HumanModelInventory;
  private readonly mixer: THREE.AnimationMixer;
  private readonly clips: Map<string, THREE.AnimationClip>;
  private readonly modelToWorldScale: number;
  private activeAction: THREE.AnimationAction | null = null;
  private animationFinishedHandler: ((clipName: string) => void) | null = null;

  private readonly handleMixerFinished = (event: {
    type: string;
    action?: THREE.AnimationAction;
  }): void => {
    const finishedAction = event.action;
    if (!finishedAction || finishedAction !== this.activeAction) return;
    this.animationFinishedHandler?.(finishedAction.getClip().name);
  };

  constructor(root: THREE.Object3D, clips: THREE.AnimationClip[], modelToWorldScale = 1) {
    if (!Number.isFinite(modelToWorldScale) || modelToWorldScale <= 0) {
      throw new Error("modelToWorldScale must be a finite positive number");
    }
    this.root = root;
    this.modelToWorldScale = modelToWorldScale;
    this.mixer = new THREE.AnimationMixer(root);
    this.clips = new Map(clips.map((clip) => [clip.name, clip]));
    const bones: string[] = [];
    const meshes: string[] = [];
    const morphTargets: Record<string, string[]> = {};

    root.traverse((object) => {
      if ((object as THREE.Bone).isBone) bones.push(object.name);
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
    this.mixer.addEventListener("finished", this.handleMixerFinished);
  }

  playAnimation(name: string, loop: "repeat" | "once" = "repeat", fadeSeconds = 0.18): boolean {
    const clip = this.clips.get(name);
    if (!clip) return false;

    const fade = Number.isFinite(fadeSeconds) ? Math.max(0, fadeSeconds) : 0;
    const next = this.mixer.clipAction(clip);
    const previous = this.activeAction;
    next.reset();
    next.setLoop(loop === "once" ? THREE.LoopOnce : THREE.LoopRepeat, loop === "once" ? 1 : Infinity);
    next.clampWhenFinished = loop === "once";

    if (previous && previous !== next) {
      next.crossFadeFrom(previous, fade, false).play();
    } else {
      this.mixer.stopAllAction();
      next.reset().fadeIn(fade).play();
    }

    this.activeAction = next;
    return true;
  }

  setAnimationFinishedHandler(handler: ((clipName: string) => void) | null): void {
    this.animationFinishedHandler = handler;
  }

  setPose(snapshot: PoseSnapshot): { applied: string[]; missing: string[] } {
    if (snapshot.schemaVersion !== 1 || snapshot.coordinateSystem.units !== "meters" ||
        snapshot.coordinateSystem.upAxis !== "+Y" || snapshot.coordinateSystem.handedness !== "right") {
      throw new Error("Unsupported pose snapshot schema or coordinate system");
    }

    const applied: string[] = [];
    const missing: string[] = [];
    for (const [name, transform] of Object.entries(snapshot.joints)) {
      const bone = this.root.getObjectByName(name);
      if (!bone || !(bone as THREE.Bone).isBone) {
        missing.push(name);
        continue;
      }
      if (transform.position) {
        const [x, y, z] = transform.position;
        if (![x, y, z].every(Number.isFinite)) {
          throw new Error(`Joint position for "${name}" must contain finite meter values`);
        }
        bone.position.set(
          x / this.modelToWorldScale,
          y / this.modelToWorldScale,
          z / this.modelToWorldScale
        );
      }
      if (transform.quaternion) {
        if (!transform.quaternion.every(Number.isFinite)) {
          throw new Error(`Joint quaternion for "${name}" must contain finite values`);
        }
        bone.quaternion.fromArray(transform.quaternion).normalize();
      }
      applied.push(name);
    }

    if (snapshot.root) {
      if (snapshot.root.position) {
        if (!snapshot.root.position.every(Number.isFinite)) {
          throw new Error("Root position must contain finite world-space meter values");
        }
        this.root.position.fromArray(snapshot.root.position);
      }
      if (snapshot.root.quaternion) {
        if (!snapshot.root.quaternion.every(Number.isFinite)) {
          throw new Error("Root quaternion must contain finite values");
        }
        this.root.quaternion.fromArray(snapshot.root.quaternion).normalize();
      }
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
        if (!Number.isFinite(rawWeight)) {
          throw new Error(`Morph weight for "${name}" must be finite`);
        }
        // glTF morph weights are finite scalar coefficients, not universally 0..1.\n        // MHR exports signed facial coefficients and identity coefficients outside that interval.\n        mesh.morphTargetInfluences[index] = rawWeight;
        applied.push(`${mesh.name || mesh.uuid}:${name}`);
      }
    });
    for (const name of Object.keys(weights)) {
      if (!applied.some((item) => item.endsWith(`:${name}`))) missing.push(name);
    }
    return { applied, missing };
  }

  setCameraTarget(target: THREE.Vector3): void {
    this.root.userData.cameraTarget = target.clone();
  }

  setTimeScale(scale: number): void {
    this.mixer.timeScale = Number.isFinite(scale) ? Math.max(0, scale) : 1;
  }

  stopAnimation(): void {
    this.mixer.timeScale = 1;
    this.mixer.stopAllAction();
    this.activeAction = null;
  }

  update(deltaSeconds: number): void {
    this.mixer.update(Number.isFinite(deltaSeconds) ? Math.max(0, deltaSeconds) : 0);
  }

  dispose(): void {
    this.mixer.removeEventListener("finished", this.handleMixerFinished);
    this.mixer.stopAllAction();
    this.activeAction = null;
    this.animationFinishedHandler = null;
    this.clips.clear();
  }
}
