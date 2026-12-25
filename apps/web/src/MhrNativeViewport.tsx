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
  const [expressions, setExpressions] = useState<string[]>([]);
  const [selectedExpression, setSelectedExpression] = useState("");
  const [expressionValue, setExpressionValue] = useState(0);
  const [surfaceReady, setSurfaceReady] = useState(false);
  const [applyingExpression, setApplyingExpression] = useState(false);
  const surfaceRef = useRef<MhrNativeSurfaceController | null>(null);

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
    surfaceRef.current = surface;
    setSurfaceReady(false);
    setExpressions([]);
    setError("");

    const animate = () => {
      animationFrame = window.requestAnimationFrame(animate);
      controls.update();
      renderer.render(scene, camera);
    };
    animate();

    void (async () => {
      try {
        await surface.initialize({ signal: abort.signal });
        const [metadataResponse, response] = await Promise.all([
          fetch(`${MHR_API_BASE}/api/v1/metadata`, { signal: abort.signal, headers: { Accept: "application/json" } }),
          surface.deform(NEUTRAL_REQUEST, { signal: abort.signal })
        ]);
        if (!metadataResponse.ok) throw new Error(`MHR metadata request failed with HTTP ${metadataResponse.status}`);
        const metadata = await metadataResponse.json() as { face_expression_names?: unknown };
        if (!Array.isArray(metadata.face_expression_names) || metadata.face_expression_names.length !== 72 ||
            !metadata.face_expression_names.every((name) => typeof name === "string")) {
          throw new Error("MHR runtime returned invalid facial expression metadata");
        }
        if (disposed || !response) return;
        setExpressions(metadata.face_expression_names as string[]);
        setSelectedExpression((metadata.face_expression_names as string[])[0]);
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
        setSurfaceReady(true);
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
      if (surfaceRef.current === surface) surfaceRef.current = null;
      surface.dispose();
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, [retryRevision]);


  const applyExpression = async () => {
    const surface = surfaceRef.current;
    const index = expressions.indexOf(selectedExpression);
    if (!surface || !surfaceReady || index < 0 || applyingExpression) return;
    const coefficients = Array(72).fill(0) as number[];
    coefficients[index] = expressionValue;
    setApplyingExpression(true);
    try {
      const result = await surface.deform({
        ...NEUTRAL_REQUEST,
        face_expr_coeffs: coefficients
      });
      if (result) setStatus(`FACIAL EXPRESSION · ${selectedExpression} · ${expressionValue.toFixed(2)}`);
    } catch (cause) {
      const detail = cause instanceof Error ? cause.message : "Expression inference failed";
      setError(detail);
      setStatus("FACIAL EXPRESSION UPDATE FAILED");
    } finally {
      setApplyingExpression(false);
    }
  };

  return (
    <div className="human-viewport">
      <div className="human-canvas" ref={hostRef} />
      <div className="model-overlay">
        <span className={status.includes("READY") ? "model-indicator ready" : "model-indicator"} />
        {status}
      </div>
      {error && <div className="model-hint">MHR: {error}. Check the MHR service health endpoint and install the licensed LOD 1 runtime assets.<button className="mhr-retry" onClick={() => { setError(""); setVertexCount(0); setSurfaceReady(false); setStatus("RECONNECTING TO MHR RUNTIME"); setRetryRevision((value) => value + 1); }}>RETRY CONNECTION</button></div>}
      {surfaceReady && expressions.length === 72 && <div className="mhr-expression-control"><label htmlFor="mhr-expression">FACIAL EXPRESSION</label><select id="mhr-expression" value={selectedExpression} onChange={(event) => { setSelectedExpression(event.target.value); setExpressionValue(0); }} disabled={applyingExpression}>{expressions.map((name) => <option key={name} value={name}>{name}</option>)}</select><input aria-label="MHR facial expression coefficient" type="range" min="-1" max="1" step="0.01" value={expressionValue} onChange={(event) => setExpressionValue(Number(event.target.value))} disabled={applyingExpression}/><output>{expressionValue.toFixed(2)}</output><button className="mhr-retry" onClick={() => void applyExpression()} disabled={applyingExpression}>{applyingExpression ? "EVALUATING..." : "APPLY EXPRESSION"}</button></div>}
      <div className="animation-overlay">{vertexCount ? `${vertexCount.toLocaleString()} VERTICES · NATIVE MHR TOPOLOGY · ONE-SHOT NEUTRAL INFERENCE` : "WAITING FOR NATIVE MHR MESH"}</div>
      <div className="viewport-help">DRAG TO ORBIT · SCROLL TO ZOOM</div>
    </div>
  );
}
