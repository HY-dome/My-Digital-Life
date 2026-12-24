import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";

type Props = { modelUrl?: string; action?: string };

function normalizeClipName(name: string): string {
  return name.toLowerCase().replace(/[^a-z0-9]/g, "");
}

function findClip(clips: THREE.AnimationClip[], action: string): THREE.AnimationClip | undefined {
  const target = normalizeClipName(action);
  const aliases: Record<string, string[]> = {
    IDLE: ["idle", "stand", "standing", "breathing"],
    WALK: ["walk", "walking", "locomotion"],
    TURN: ["turn", "rotate", "lookaround"],
    SIT: ["sit", "sitting", "seated"],
    STAND: ["stand", "standing", "getup"],
    WAVE: ["wave", "waving", "hello"],
    LOOK: ["look", "looking", "inspect", "headturn"]
  };
  const candidates = aliases[action] ?? [target];
  return clips.find((clip) => {
    const name = normalizeClipName(clip.name);
    return candidates.some((candidate) => name === candidate || name.includes(candidate));
  });
}

export default function HumanViewport({ modelUrl = "/assets/human/human.glb", action = "IDLE" }: Props) {
  const hostRef = useRef<HTMLDivElement>(null);
  const mixerRef = useRef<THREE.AnimationMixer | null>(null);
  const clipsRef = useRef<THREE.AnimationClip[]>([]);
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

    const loader = new GLTFLoader();
    const abortController = new AbortController();
    fetch(modelUrl, { method: "HEAD", signal: abortController.signal })
      .then((response) => {
        if (disposed) return;
        if (response.status === 404) {
          setModelStatus("missing");
          setAnimationStatus("NO MODEL / ANIMATION UNAVAILABLE");
          return;
        }
        if (!response.ok) {
          setModelStatus("error");
          setAnimationStatus("MODEL REQUEST FAILED");
          return;
        }
        loader.load(
          modelUrl,
          (gltf) => {
            if (disposed) {
              gltf.scene.traverse((object) => {
                if (object instanceof THREE.Mesh) {
                  object.geometry.dispose();
                  const materials = Array.isArray(object.material) ? object.material : [object.material];
                  materials.forEach((material) => material.dispose());
                }
              });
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
            setModelStatus("ready");
            setAnimationStatus(gltf.animations.length ? `${gltf.animations.length} CLIPS AVAILABLE` : "MODEL HAS NO ANIMATION CLIPS");
          },
          undefined,
          () => {
            if (!disposed) {
              setModelStatus("error");
              setAnimationStatus("ANIMATION MODEL LOAD FAILED");
            }
          }
        );
      })
      .catch((error: unknown) => {
        if (disposed || (error instanceof DOMException && error.name === "AbortError")) return;
        setModelStatus("error");
        setAnimationStatus("MODEL REQUEST FAILED");
      });

    const animate = () => {
      animationFrame = window.requestAnimationFrame(animate);
      mixerRef.current?.update(clock.getDelta());
      controls.update();
      renderer.render(scene, camera);
    };
    animate();

    return () => {
      disposed = true;
      abortController.abort();
      window.cancelAnimationFrame(animationFrame);
      observer.disconnect();
      controls.dispose();
      mixerRef.current?.stopAllAction();
      mixerRef.current = null;
      clipsRef.current = [];
      if (model) {
        scene.remove(model);
        model.traverse((object) => {
          if (object instanceof THREE.Mesh) {
            object.geometry.dispose();
            const materials = Array.isArray(object.material) ? object.material : [object.material];
            materials.forEach((material) => material.dispose());
          }
        });
      }
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, [modelUrl]);

  useEffect(() => {
    if (modelStatus !== "ready" || !mixerRef.current) return;
    if (action === "PAUSE" || action === "STOP") {
      mixerRef.current.stopAllAction();
      setAnimationStatus(action === "PAUSE" ? "ANIMATION PAUSED" : "ANIMATION STOPPED");
      return;
    }
    const clip = findClip(clipsRef.current, action);
    if (!clip) {
      setAnimationStatus(`NO CLIP FOR ${action}`);
      return;
    }
    mixerRef.current.stopAllAction();
    const animation = mixerRef.current.clipAction(clip);
    animation.reset();
    animation.setLoop(THREE.LoopRepeat, Infinity);
    animation.clampWhenFinished = false;
    animation.fadeIn(0.18).play();
    setAnimationStatus(`PLAYING: ${clip.name}`);
  }, [action, modelStatus]);

  return (
    <div className="human-viewport">
      <div className="human-canvas" ref={hostRef} />
      <div className="model-overlay">
        <span className={modelStatus === "ready" ? "model-indicator ready" : "model-indicator"} />
        {modelStatus === "ready" && "LICENSED HUMAN MODEL LOADED"}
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
