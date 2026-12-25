import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { GltfHumanModelAdapter, type HumanModelAdapter, type HumanModelInventory } from "./human-model-adapter";
import type { MhrRigRuntimeController } from "./mhr-rig-runtime-controller";
import { advanceHumanViewportFrame } from "./human-viewport-runtime";
import { inspectSkinnedRigPreflight, type SkinnedRigPreflight } from "./human-rig-preflight";
import rigManifest from "./human-rig-manifest.json";

type Props = {
  modelUrl?: string;
  action?: string;
  actionRevision?: number;
  createRuntimeController?: (adapter: HumanModelAdapter) => MhrRigRuntimeController | null;
  onRuntimeControllerReady?: (controller: MhrRigRuntimeController | null) => void;
};
type RigAction = { clip: string; loop: "repeat" | "once"; returnToIdle?: boolean };
type RigManifest = { schemaVersion: number; model: { file: string; units: string; upAxis: string; forwardAxis: string }; actions: Record<string, RigAction> };
const manifest = rigManifest as RigManifest;

export default function HumanViewport({ modelUrl = "/assets/human/human.glb", action = "IDLE", actionRevision = 0, createRuntimeController, onRuntimeControllerReady }: Props) {
  const hostRef = useRef<HTMLDivElement>(null);
  const adapterRef = useRef<GltfHumanModelAdapter | null>(null);
  const runtimeControllerRef = useRef<MhrRigRuntimeController | null>(null);
  const requestedActionRef = useRef(action);
  const [modelStatus, setModelStatus] = useState<"loading" | "ready" | "error">("loading");
  const [animationStatus, setAnimationStatus] = useState("WAITING FOR MODEL");
  const [inventory, setInventory] = useState<HumanModelInventory | null>(null);
  const [rigPreflight, setRigPreflight] = useState<SkinnedRigPreflight[]>([]);
  const [selectedMorph, setSelectedMorph] = useState("");
  const [morphValue, setMorphValue] = useState(0);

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
    let runtimeController: MhrRigRuntimeController | null = null;
    let animationFrame = 0;
    let disposed = false;
    const clock = new THREE.Clock();
    adapterRef.current = null;
    setInventory(null);
    setRigPreflight([]);

    const disposeObject = (root: THREE.Object3D) => {
      root.traverse((object) => {
        if (!(object as THREE.Mesh).isMesh) return;
        const mesh = object as THREE.Mesh;
        mesh.geometry.dispose();
        const materials = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
        materials.forEach((material) => {
          Object.values(material).forEach((value) => {
            if (value instanceof THREE.Texture) value.dispose();
          });
          material.dispose();
        });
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

    const loader = new GLTFLoader();
    loader.load(modelUrl, (gltf) => {
      if (disposed) { disposeObject(gltf.scene); return; }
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

      const adapter = new GltfHumanModelAdapter(model, gltf.animations, scale);
      adapter.setAnimationFinishedHandler((finishedClipName) => {
        const completedActionId = requestedActionRef.current;
        const completedMapping = manifest.actions[completedActionId];
        if (!completedMapping || completedMapping.clip !== finishedClipName ||
            completedMapping.loop !== "once") return;

        if (!completedMapping.returnToIdle) {
          setAnimationStatus(`FINISHED: ${finishedClipName}`);
          return;
        }

        const idle = manifest.actions.IDLE;
        if (idle && adapter.playAnimation(idle.clip, idle.loop, 0.22)) {
          requestedActionRef.current = "IDLE";
          setAnimationStatus(`RETURNED TO IDLE: ${idle.clip}`);
        } else {
          setAnimationStatus(`FINISHED: ${finishedClipName} · IDLE CLIP UNAVAILABLE`);
        }
      });
      adapterRef.current = adapter;
      try {
        runtimeController = createRuntimeController?.(adapter) ?? null;
        runtimeControllerRef.current = runtimeController;
        onRuntimeControllerReady?.(runtimeController);
      } catch (error) {
        runtimeController = null;
        runtimeControllerRef.current = null;
        onRuntimeControllerReady?.(null);
        setAnimationStatus(`MHR RUNTIME NOT ATTACHED: ${error instanceof Error ? error.message : "INITIALIZATION FAILED"}`);
      }
      setInventory(adapter.inventory);
      setRigPreflight(inspectSkinnedRigPreflight(model));
      setModelStatus("ready");
      setAnimationStatus(`${gltf.animations.length} CLIPS · ${adapter.inventory.bones.length} BONES · ${Object.values(adapter.inventory.morphTargets).reduce((n, names) => n + names.length, 0)} MORPHS`);
    }, undefined, () => {
      if (!disposed) { setModelStatus("error"); setAnimationStatus("MODEL LOAD FAILED"); }
    });

    const animate = () => {
      animationFrame = window.requestAnimationFrame(animate);
      advanceHumanViewportFrame(adapterRef.current, runtimeController, clock.getDelta(), performance.now());
      controls.update();
      renderer.render(scene, camera);
    };
    animate();

    return () => {
      disposed = true;
      window.cancelAnimationFrame(animationFrame);
      observer.disconnect();
      controls.dispose();
      runtimeController?.stop();
      runtimeController = null;
      runtimeControllerRef.current = null;
      onRuntimeControllerReady?.(null);
      adapterRef.current?.dispose();
      adapterRef.current = null;
      if (model) { scene.remove(model); disposeObject(model); }
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, [modelUrl, createRuntimeController, onRuntimeControllerReady]);

  useEffect(() => {
    requestedActionRef.current = action;
    const adapter = adapterRef.current;
    if (modelStatus !== "ready" || !adapter) return;
    if (action === "PAUSE") {
      adapter.setTimeScale(0);
      runtimeControllerRef.current?.pause();
      setAnimationStatus("ANIMATION PAUSED");
      return;
    }
    if (action === "STOP") {
      adapter.stopAnimation();
      runtimeControllerRef.current?.stop();
      setAnimationStatus("ANIMATION STOPPED");
      return;
    }
    adapter.setTimeScale(1);
    const mapping = manifest.actions[action];
    if (!mapping) {
      adapter.stopAnimation();
      setAnimationStatus(`ACTION NOT MAPPED: ${action}`);
      return;
    }
    if (!adapter.playAnimation(mapping.clip, mapping.loop, 0.18)) {
      adapter.stopAnimation();
      setAnimationStatus(`MANIFEST CLIP NOT FOUND: ${mapping.clip}`);
      return;
    }
    setAnimationStatus(`PLAYING: ${mapping.clip} · ${mapping.loop.toUpperCase()}`);
  }, [action, actionRevision, modelStatus]);

  const availableMorphs = inventory
    ? [...new Set(Object.values(inventory.morphTargets).flat())].sort((a, b) => a.localeCompare(b))
    : [];
  const morphCount = inventory ? Object.values(inventory.morphTargets).reduce((n, names) => n + names.length, 0) : 0;

  useEffect(() => {
    if (!availableMorphs.length) {
      setSelectedMorph("");
      setMorphValue(0);
      return;
    }
    if (!availableMorphs.includes(selectedMorph)) {
      setSelectedMorph(availableMorphs[0]);
      setMorphValue(0);
    }
  }, [inventory, selectedMorph]);

  const applyMorphValue = (value: number) => {
    setMorphValue(value);
    if (!selectedMorph) return;
    const adapter = adapterRef.current;
    if (!adapter) return;
    const result = adapter.setExpression({ [selectedMorph]: value });
    if (result.missing.length) {
      setAnimationStatus(`MORPH TARGET NOT FOUND: ${selectedMorph}`);
    } else {
      setAnimationStatus(`EXPRESSION: ${selectedMorph} · ${value.toFixed(2)}`);
    }
  };

  return (
    <div className="human-viewport">
      <div className="human-canvas" ref={hostRef} />
      <div className="model-overlay">
        <span className={modelStatus === "ready" ? "model-indicator ready" : "model-indicator"} />
        {modelStatus === "ready" && "HUMAN GLTF MODEL LOADED"}
        {modelStatus === "loading" && "LOADING GLTF HUMAN MODEL"}
        {modelStatus === "error" && "MODEL LOAD FAILED"}
      </div>
      {modelStatus === "error" && <div className="model-hint">Could not load <code>apps/web/public/assets/human/human.glb</code>. Verify the file path, format and browser network response.</div>}
      <div className="animation-overlay">{animationStatus}</div>
      {modelStatus === "ready" && morphCount > 0 && <div className="morph-control">
        <label htmlFor="human-morph-select">FACE / BODY MORPH</label>
        <select
          id="human-morph-select"
          value={selectedMorph}
          onChange={(event) => {
            if (selectedMorph) adapterRef.current?.setExpression({ [selectedMorph]: 0 });
            setSelectedMorph(event.target.value);
            setMorphValue(0);
            adapterRef.current?.setExpression({ [event.target.value]: 0 });
          }}
        >
          {availableMorphs.map((name) => <option key={name} value={name}>{name}</option>)}
        </select>
        <input
          aria-label="Morph coefficient"
          type="range"
          min="-1"
          max="1"
          step="0.01"
          value={morphValue}
          onChange={(event) => applyMorphValue(Number(event.target.value))}
        />
        <output>{morphValue.toFixed(2)}</output>
      </div>}
      {inventory && <div className="rig-diagnostics"><b>RIG DIAGNOSTICS</b><span>{inventory.bones.length} BONES</span><span>{inventory.meshes.length} MESHES</span><span>{morphCount} MORPH TARGETS</span><span>{inventory.animationClips.length} CLIPS</span><details className="rig-inventory"><summary>INSPECT MODEL INVENTORY</summary><section><strong>SKINNED RIG BIND-POSE PREFLIGHT</strong>{rigPreflight.length ? rigPreflight.map((rig) => <div key={rig.meshName}><code>{rig.meshName} · {rig.jointCount} JOINTS · {rig.valid ? "BIND POSE VALID" : "BIND POSE INVALID"}</code>{rig.error && <small>{rig.error}</small>}</div>) : <small>No skinned meshes detected; bone inventory alone is not a bound skeleton.</small>}</section><section><strong>ANIMATION CLIPS</strong>{inventory.animationClips.length ? inventory.animationClips.map((clip) => <code key={clip.name}>{clip.name} · {clip.durationSeconds.toFixed(2)}s</code>) : <small>None exported</small>}</section><section><strong>SKELETON BONES</strong>{inventory.bones.length ? inventory.bones.map((name, index) => <code key={`${name}-${index}`}>{name}</code>) : <small>No bones detected</small>}</section><section><strong>MESHES</strong>{inventory.meshes.length ? inventory.meshes.map((name, index) => <code key={`${name}-${index}`}>{name}</code>) : <small>No meshes detected</small>}</section><section><strong>MORPH TARGETS</strong>{Object.entries(inventory.morphTargets).map(([mesh, names]) => <div key={mesh}><em>{mesh}</em>{names.length ? names.map((name, index) => <code key={`${name}-${index}`}>{name}</code>) : <small>No morph targets</small>}</div>)}</section></details></div>}
      <div className="viewport-help">DRAG TO ORBIT · SCROLL TO ZOOM</div>
    </div>
  );
}
