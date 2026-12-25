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

type MhrPoseParameter = {
  index: number;
  name: string;
  label: string;
  category: string;
  min: number | null;
  max: number | null;
  bounded: boolean;
  value: number;
  joints: string[];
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
  const [expressionCoefficients, setExpressionCoefficients] = useState<number[]>(Array(72).fill(0));
  const [poseParameters, setPoseParameters] = useState<MhrPoseParameter[]>([]);
  const [selectedPoseIndex, setSelectedPoseIndex] = useState(0);
  const [poseValue, setPoseValue] = useState(0);
  const [poseCoefficients, setPoseCoefficients] = useState<number[]>(Array(204).fill(0));
  const [surfaceReady, setSurfaceReady] = useState(false);
  const [applyingExpression, setApplyingExpression] = useState(false);
  const [applyingPose, setApplyingPose] = useState(false);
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
    setPoseParameters([]);
    setPoseCoefficients(Array(204).fill(0));
    setExpressionCoefficients(Array(72).fill(0));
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
        const metadata = await metadataResponse.json() as {
          face_expression_names?: unknown;
          pose_metadata_available?: unknown;
          pose_parameters?: unknown;
        };
        if (!Array.isArray(metadata.face_expression_names) || metadata.face_expression_names.length !== 72 ||
            !metadata.face_expression_names.every((name) => typeof name === "string")) {
          throw new Error("MHR runtime returned invalid facial expression metadata");
        }
        const poses = metadata.pose_parameters;
        if (metadata.pose_metadata_available === true &&
            (!Array.isArray(poses) || poses.length !== 204 || !poses.every((item) => {
              if (!item || typeof item !== "object") return false;
              const value = item as Record<string, unknown>;
              return Number.isInteger(value.index) && typeof value.name === "string" &&
                typeof value.category === "string" && typeof value.bounded === "boolean" &&
                (value.bounded
                  ? typeof value.min === "number" && typeof value.max === "number" &&
                    Number.isFinite(value.min) && Number.isFinite(value.max) && value.min <= value.max
                  : value.min === null && value.max === null) &&
                Array.isArray(value.joints) && value.joints.every((joint) => typeof joint === "string");
            }))) {
          throw new Error("MHR runtime returned invalid pose parameter metadata");
        }
        if (disposed || !response) return;
        setExpressions(metadata.face_expression_names as string[]);
        setSelectedExpression((metadata.face_expression_names as string[])[0]);
        if (metadata.pose_metadata_available === true) {
          setPoseParameters(poses as MhrPoseParameter[]);
          setSelectedPoseIndex(0);
        }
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
    if (!surface || !surfaceReady || index < 0 || applyingExpression || applyingPose) return;
    const coefficients = [...expressionCoefficients];
    coefficients[index] = expressionValue;
    setApplyingExpression(true);
    try {
      const result = await surface.deform({
        ...NEUTRAL_REQUEST,
        model_parameters: poseCoefficients,
        face_expr_coeffs: coefficients
      });
      if (result) {
        setExpressionCoefficients(coefficients);
        setStatus(`FACIAL EXPRESSION · ${selectedExpression} · ${expressionValue.toFixed(2)}`);
      }
    } catch (cause) {
      const detail = cause instanceof Error ? cause.message : "Expression inference failed";
      setError(detail);
      setStatus("FACIAL EXPRESSION UPDATE FAILED");
    } finally {
      setApplyingExpression(false);
    }
  };

  const applyPoseParameter = async () => {
    const surface = surfaceRef.current;
    const parameter = poseParameters[selectedPoseIndex];
    if (!surface || !surfaceReady || !parameter || !parameter.bounded || applyingPose || applyingExpression) return;
    const coefficients = [...poseCoefficients];
    coefficients[selectedPoseIndex] = poseValue;
    setApplyingPose(true);
    try {
      const result = await surface.deform({
        ...NEUTRAL_REQUEST,
        model_parameters: coefficients,
        face_expr_coeffs: expressionCoefficients
      });
      if (result) {
        setPoseCoefficients(coefficients);
        setStatus(`POSE PARAMETER · ${parameter.name} · ${poseValue.toFixed(2)}`);
      }
    } catch (cause) {
      const detail = cause instanceof Error ? cause.message : "Pose inference failed";
      setError(detail);
      setStatus("POSE PARAMETER UPDATE FAILED");
    } finally {
      setApplyingPose(false);
    }
  };

  const selectedPoseParameter = poseParameters[selectedPoseIndex];

  return (
    <div className="human-viewport">
      <div className="human-canvas" ref={hostRef} />
      <div className="model-overlay">
        <span className={status.includes("READY") ? "model-indicator ready" : "model-indicator"} />
        {status}
      </div>
      {error && <div className="model-hint">MHR: {error}. Check the MHR service health endpoint and install the licensed LOD 1 runtime assets.<button className="mhr-retry" onClick={() => { setError(""); setVertexCount(0); setSurfaceReady(false); setStatus("RECONNECTING TO MHR RUNTIME"); setRetryRevision((value) => value + 1); }}>RETRY CONNECTION</button></div>}
      {surfaceReady && expressions.length === 72 && <div className="mhr-controls">
        {poseParameters.length === 204 && selectedPoseParameter && <section className="mhr-pose-control">
          <label htmlFor="mhr-pose">BODY / RIG PARAMETER</label>
          <select id="mhr-pose" value={selectedPoseIndex} onChange={(event) => {
            const index = Number(event.target.value);
            setSelectedPoseIndex(index);
            setPoseValue(poseCoefficients[index] ?? 0);
          }} disabled={applyingPose || applyingExpression}>
            {poseParameters.map((parameter) => <option key={parameter.index} value={parameter.index}>{String(parameter.index + 1).padStart(3, "0")} · {parameter.name} · {parameter.category}</option>)}
          </select>
          {selectedPoseParameter.bounded && selectedPoseParameter.min !== null && selectedPoseParameter.max !== null ? <>
            <input aria-label="MHR pose parameter value" type="range" min={selectedPoseParameter.min} max={selectedPoseParameter.max} step="0.01" value={poseValue} onChange={(event) => {
              setPoseValue(Number(event.target.value));
            }} disabled={applyingPose || applyingExpression}/>
            <output>{poseValue.toFixed(3)} · [{selectedPoseParameter.min.toFixed(2)}, {selectedPoseParameter.max.toFixed(2)}]</output>
          </> : <small>NO EXPLICIT MHR MIN/MAX LIMIT · EDITING DISABLED</small>}
          <small>{selectedPoseParameter.joints.length ? selectedPoseParameter.joints.join(", ") : "No direct joint influence listed"}</small>
          <button className="mhr-retry" onClick={() => void applyPoseParameter()} disabled={!selectedPoseParameter.bounded || applyingPose || applyingExpression}>{applyingPose ? "EVALUATING..." : "APPLY POSE PARAMETER"}</button>
        </section>}
        <section className="mhr-expression-control">
          <label htmlFor="mhr-expression">FACIAL EXPRESSION</label>
          <select id="mhr-expression" value={selectedExpression} onChange={(event) => {
            const index = expressions.indexOf(event.target.value);
            setSelectedExpression(event.target.value);
            setExpressionValue(expressionCoefficients[index] ?? 0);
          }} disabled={applyingExpression || applyingPose}>{expressions.map((name) => <option key={name} value={name}>{name}</option>)}</select>
          <input aria-label="MHR facial expression coefficient" type="range" min="-1" max="1" step="0.01" value={expressionValue} onChange={(event) => setExpressionValue(Number(event.target.value))} disabled={applyingExpression || applyingPose}/>
          <output>{expressionValue.toFixed(2)}</output>
          <button className="mhr-retry" onClick={() => void applyExpression()} disabled={applyingExpression || applyingPose}>{applyingExpression ? "EVALUATING..." : "APPLY EXPRESSION"}</button>
        </section>
      </div>}
      <div className="animation-overlay">{vertexCount ? `${vertexCount.toLocaleString()} VERTICES · NATIVE MHR TOPOLOGY · ONE-SHOT NEUTRAL INFERENCE` : "WAITING FOR NATIVE MHR MESH"}</div>
      <div className="viewport-help">DRAG TO ORBIT · SCROLL TO ZOOM</div>
    </div>
  );
}
