/// <reference types="vite/client" />
import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { MhrDeformClient } from "./mhr-deform-client";
import { MhrNativeSurfaceController } from "./mhr-native-surface";
import { MhrTopologyClient } from "./mhr-topology";

const MHR_API_BASE = (import.meta.env.VITE_MHR_API_URL ?? "http://127.0.0.1:8892").replace(/\/$/, "");
const NEUTRAL_REQUEST = {
  identity_coeffs: Array(45).fill(0),
  model_parameters: Array(204).fill(0),
  face_expr_coeffs: Array(72).fill(0)
};

export default function MhrNativeViewport() {
  const hostRef = useRef<HTMLDivElement>(null);
  const [status, setStatus] = useState("CONNECTING TO MHR RUNTIME");
  const [error, setError] = useState("");
  const [vertexCount, setVertexCount] = useState(0);
  const [retryRevision, setRetryRevision] = useState(0);

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    let disposed = false;
    let animationFrame = 0;
    const abort = new AbortController();
    const scene = new THREE.Scene();
    scene.background = new THREE.Color("#081426");
    const camera = new THREE.PerspectiveCamera(38, 1, 0.1, 100);
    camera.position.set(0, 1.35, 3.4);
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.15;
    host.appendChild(renderer.domElement);

    scene.add(new THREE.HemisphereLight(0xc9edff, 0x142033, 2.1));
    const key = new THREE.DirectionalLight(0xffffff, 2.5);
    key.position.set(2.5, 4, 3);
    scene.add(key);
    const rim = new THREE.PointLight(0x377dff, 18, 12);
    rim.position.set(-2, 1.8, -2);
    scene.add(rim);
    const grid = new THREE.GridHelper(8, 32, 0x27616d, 0x19334c);
    grid.position.y = -0.01;
    scene.add(grid);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.target.set(0, 0.9, 0);
    controls.enableDamping = true;
    controls.dampingFactor = 0.06;
    controls.minDistance = 0.7;
    controls.maxDistance = 8;
    controls.maxPolarAngle = Math.PI * 0.88;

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

    const topology = new MhrTopologyClient({ endpoint: `${MHR_API_BASE}/api/v1/topology` });
    const deform = new MhrDeformClient({ endpoint: `${MHR_API_BASE}/api/v1/deform` });
    const surface = new MhrNativeSurfaceController(scene, topology, deform);

    const animate = () => {
      animationFrame = window.requestAnimationFrame(animate);
      controls.update();
      renderer.render(scene, camera);
    };
    animate();

    void (async () => {
      try {
        await surface.initialize({ signal: abort.signal });
        const response = await surface.deform(NEUTRAL_REQUEST, { signal: abort.signal });
        if (disposed || !response) return;
        const geometry = surface.mesh.geometry;
        geometry.computeBoundingBox();
        const bounds = geometry.boundingBox;
        if (!bounds) throw new Error("MHR returned geometry without measurable bounds");
        const size = bounds.getSize(new THREE.Vector3());
        const center = bounds.getCenter(new THREE.Vector3());
        const scale = 1.75 / Math.max(size.y, size.x, size.z, 0.001);
        surface.mesh.scale.setScalar(scale);
        surface.mesh.position.set(-center.x * scale, -bounds.min.y * scale, -center.z * scale);
        controls.target.set(0, 0.9, 0);
        controls.update();
        setVertexCount(response.vertex_count);
        setStatus("NATIVE MHR SURFACE READY · NEUTRAL POSE");
      } catch (cause) {
        if (disposed || abort.signal.aborted) return;
        const detail = cause instanceof Error ? cause.message : "Unknown runtime error";
        setError(detail);
        setStatus("MHR RUNTIME OR MODEL ASSETS UNAVAILABLE");
      }
    })();

    return () => {
      disposed = true;
      abort.abort();
      window.cancelAnimationFrame(animationFrame);
      observer.disconnect();
      controls.dispose();
      surface.dispose();
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, [retryRevision]);

  return (
    <div className="human-viewport">
      <div className="human-canvas" ref={hostRef} />
      <div className="model-overlay">
        <span className={status.includes("READY") ? "model-indicator ready" : "model-indicator"} />
        {status}
      </div>
      {error && <div className="model-hint">MHR: {error}. Check the MHR service health endpoint and install the licensed LOD 1 runtime assets.<button className="mhr-retry" onClick={() => { setError(""); setVertexCount(0); setStatus("RECONNECTING TO MHR RUNTIME"); setRetryRevision((value) => value + 1); }}>RETRY CONNECTION</button></div>}
      <div className="animation-overlay">{vertexCount ? `${vertexCount.toLocaleString()} VERTICES · NATIVE MHR TOPOLOGY · ONE-SHOT NEUTRAL INFERENCE` : "WAITING FOR NATIVE MHR MESH"}</div>
      <div className="viewport-help">DRAG TO ORBIT · SCROLL TO ZOOM</div>
    </div>
  );
}
