import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import rigManifest from "./human-rig-manifest.json";

type Props = { modelUrl?: string; action?: string };
type RigAction = { clip: string; loop: "repeat" | "once"; returnToIdle?: boolean };
type RigManifest = {
  schemaVersion: number;
  model: { file: string; units: string; upAxis: string; forwardAxis: string };
  actions: Record<string, RigAction>;
};
const manifest = rigManifest as RigManifest;

function exactClip(clips: THREE.AnimationClip[], clipName: string): THREE.AnimationClip | undefined {
  return clips.find((clip) => clip.name === clipName);
}

export default function HumanViewport({ modelUrl = "/assets/human/human.glb", action = "IDLE" }: Props) {
  const hostRef = useRef<HTMLDivElement>(null);
  const mixerRef = useRef<THREE.AnimationMixer | null>(null);
  const clipsRef = useRef<THREE.AnimationClip[]>([]);
  const activeActionRef = useRef<THREE.AnimationAction | null>(null);
  const [modelStatus, setModelStatus] = useState<"loading" | "ready" | "missing" | "error">("loading");
  const [animationStatus, setAnimationStatus] = useState("WAITING FOR MODEL");

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color("#081426");
    const camera = new THREE.PerspectiveCamera(38, 1, 0.1, 100);
    camera.position.set(0, 1.45, 3.8);
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.15;
    host.appendChild(renderer.domElement);

    scene.add(new THREE.HemisphereLight(0xc9edff, 0x142033, 2.1));
    const key = new THREE.DirectionalLight(0x8be8ee, 2.8);
    key.position.set(2.5, 4, 3);
    scene.add(key);
    const rim = new THREE.PointLight(0x377dff, 18, 12);
    rim.position.set(-2, 1.8, -2);
    scene.add(rim);
    const grid = new THREE.GridHelper(8, 32, 0x27616d, 0x19334c);
    grid.position.y = -0.01;
    scene.add(grid);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.target.set(0, 1, 0);
    controls.enableDamping = true;
    controls.dampingFactor = 0.06;
    controls.minDistance = 1.2;
    controls.maxDistance = 8;
    controls.maxPolarAngle = Math.PI * 0.88;

    let model: THREE.Object3D | undefined;
    let animationFrame = 0;
    let disposed = false;
    const clock = new THREE.Clock();
    mixerRef.current = null;
    clipsRef.current = [];
    activeActionRef.current = null;

    const disposeObject = (root: THREE.Object3D) => {
      root.traverse((object) => {
        if (object instanceof THREE.Mesh) {
          object.geometry.dispose();
          const materials = Array.isArray(object.material) ? object.material : [object.material];
          materials.forEach((material) => material.dispose());
        }
      });
    };

    const resize = () => {
      const width = Math.max(host.clientWidth, 1);
      const height = Math.max(host.clientHeight, 1);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
      renderer.setSize(width, height, false);
    };
    const observer = new ResizeObserver(resize);
    observer.observe(host);
    resize();

    // Load the GLB directly. Some static hosts/CDNs do not implement HEAD consistently.
    const loader = new GLTFLoader();
    loader.load(
      modelUrl,
      (gltf) => {
        if (disposed) {
          disposeObject(gltf.scene);
          return;
        }
        model = gltf.scene;
        const bounds = new THREE.Box3().setFromObject(model);
        const size = bounds.getSize(new THREE.Vector3());
        const center = bounds.getCenter(new THREE.Vector3());
        const scale = 1.75 / Math.max(size.y, 0.001);
        model.scale.setScalar(scale);
        model.position.set(-center.x * scale, -bounds.min.y * scale, -center.z * scale);
        scene.add(model);
        controls.target.set(0, 0.9, 0);
        controls.update();
        clipsRef.current = gltf.animations;
        mixerRef.current = new THREE.AnimationMixer(model);
        mixerRef.current.addEventListener("finished", (event) => {
          if (activeActionRef.current !== event.action) return;
          const finishedName = event.action.getClip().name;
          activeActionRef.current = null;
          const completed = Object.entries(manifest.actions).find(([, value]) => value.clip === finishedName);
          if (completed?.[1].returnToIdle) {
            const idle = manifest.actions.IDLE;
            const idleClip = idle ? exactClip(clipsRef.current, idle.clip) : undefined;
            if (idle && idleClip) {
              const idleAction = mixerRef.current?.clipAction(idleClip);
              if (idleAction) {
                idleAction.reset().setLoop(THREE.LoopRepeat, Infinity).fadeIn(0.15).play();
                activeActionRef.current = idleAction;
                setAnimationStatus(`RETURNED TO IDLE: ${idle.clip}`);
                return;
              }
            }
          }
          setAnimationStatus(`COMPLETED: ${finishedName}`);
        });
        setModelStatus("ready");
        setAnimationStatus(gltf.animations.length ? `${gltf.animations.length} CLIPS AVAILABLE` : "MODEL HAS NO ANIMATION CLIPS");
      },
      undefined,
      () => {
        if (!disposed) {
          setModelStatus("error");
          setAnimationStatus("MODEL LOAD FAILED");
        }
      }
    );

    const animate = () => {
      animationFrame = window.requestAnimationFrame(animate);
      mixerRef.current?.update(clock.getDelta());
      controls.update();
      renderer.render(scene, camera);
    };
    animate();

    return () => {
      disposed = true;
      window.cancelAnimationFrame(animationFrame);
      observer.disconnect();
      controls.dispose();
      mixerRef.current?.stopAllAction();
      mixerRef.current = null;
      clipsRef.current = [];
      activeActionRef.current = null;
      if (model) {
        scene.remove(model);
        disposeObject(model);
      }
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, [modelUrl]);

  useEffect(() => {
    const mixer = mixerRef.current;
    if (modelStatus !== "ready" || !mixer) return;
    if (action === "PAUSE") {
      mixer.timeScale = 0;
      setAnimationStatus("ANIMATION PAUSED");
      return;
    }
    if (action === "STOP") {
      mixer.timeScale = 1;
      mixer.stopAllAction();
      activeActionRef.current = null;
      setAnimationStatus("ANIMATION STOPPED");
      return;
    }

    mixer.timeScale = 1;
    const mapping = manifest.actions[action];
    const clip = mapping ? exactClip(clipsRef.current, mapping.clip) : undefined;
    if (!mapping || !clip) {
      mixer.stopAllAction();
      activeActionRef.current = null;
      setAnimationStatus(mapping ? `MANIFEST CLIP NOT FOUND: ${mapping.clip}` : `ACTION NOT MAPPED: ${action}`);
      return;
    }

    const previous = activeActionRef.current;
    const next = mixer.clipAction(clip);
    next.reset();
    if (mapping.loop === "once") {
      next.setLoop(THREE.LoopOnce, 1);
      next.clampWhenFinished = true;
    } else {
      next.setLoop(THREE.LoopRepeat, Infinity);
      next.clampWhenFinished = false;
    }
    if (previous && previous !== next) {
      next.crossFadeFrom(previous, 0.18, false);
    } else {
      mixer.stopAllAction();
      next.fadeIn(0.18);
    }
    next.play();
    activeActionRef.current = next;
    setAnimationStatus(`PLAYING: ${clip.name} · ${mapping.loop.toUpperCase()}`);
  }, [action, modelStatus]);

  return (
    <div className="human-viewport">
      <div className="human-canvas" ref={hostRef} />
      <div className="model-overlay">
        <span className={modelStatus === "ready" ? "model-indicator ready" : "model-indicator"} />
        {modelStatus === "ready" && "HUMAN GLTF MODEL LOADED"}
        {modelStatus === "loading" && "LOADING GLTF HUMAN MODEL"}
        {modelStatus === "missing" && "MODEL ASSET NOT INSTALLED"}
        {modelStatus === "error" && "MODEL LOAD FAILED"}
      </div>
      {modelStatus === "missing" && (
        <div className="model-hint">
          Add an authorized rigged GLB file at <code>apps/web/public/assets/human/human.glb</code>.
          The viewer will load it automatically.
        </div>
      )}
      <div className="animation-overlay">{animationStatus}</div>
      <div className="viewport-help">DRAG TO ORBIT · SCROLL TO ZOOM</div>
    </div>
  );
}
