/// <reference types="vite/client" />
import { useEffect, useMemo, useRef, useState, type ChangeEvent } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { MhrDeformClient } from "./mhr-deform-client";
import { MhrPoseSensitivityClient, type MhrPoseSensitivityResponse } from "./mhr-pose-sensitivity-client";
import { resolveMhrApiBase } from "./mhr-api-url";
import { assertMhrRuntimeReady } from "./mhr-runtime-health";
import { MhrNativeSurfaceController } from "./mhr-native-surface";
import { MhrTopologyClient } from "./mhr-topology";
import { MhrSkeletonOverlay } from "./mhr-skeleton-overlay";
import { auditMhrSkeletonSurfaceBounds, type MhrSkeletonSurfaceBoundsAudit } from "./mhr-skeleton-surface-audit";
import type { MhrGlobalSkeleton } from "./mhr-skeleton-transforms";
import type { MhrPoseRoundTripMetrics, MhrPoseSolveResult } from "./mhr-pose-inverse-solver";
import {
  applyMhrSimulationPoseToSurface,
  MhrMeshRollbackError,
  MhrPoseFitRejectedError,
  type MhrMeshTransactionReport
} from "./mhr-simulation-pose-bridge";
import type { MhrSimulationPoseRequest } from "./mhr-simulation-retarget-request";
import { validateMhrRigMetadata } from "./mhr-rig-metadata";
import { validateMhrPoseInfluenceMetadata, type MhrPoseParameter } from "./mhr-pose-influence";
import { auditMhrPoseRotationCoordinates } from "./mhr-pose-rotation-coordinate-audit";
import { buildMhrJointInspection, type MhrJointInspection } from "./mhr-joint-inspector";
import { analyzeMhrMotionClip } from "./mhr-motion-analysis";
import { analyzeMhrMotionRigProjection } from "./mhr-motion-rig-projection";
import { analyzeMhrSkeletonMotion, type MhrSkeletonMotionAnalysis, type MhrSkeletonMotionSample } from "./mhr-skeleton-motion-analysis";
import { analyzeMhrActionSemanticProfile, type MhrActionSemanticValidation } from "./mhr-action-semantic-validation";
import { createMhrActionSemanticProfileFromReference } from "./mhr-action-semantic-calibration-authoring";
import {
  MhrMotionPlaybackController,
  validateMhrMotionClip,
  type MhrMotionFrame,
  type MhrMotionPlaybackState,
  type MhrPoseParameterLimit
} from "./mhr-motion-timeline";
import {
  resolveMhrActionBinding,
  MHR_CLIP_ACTIONS,
  type MhrActionBinding,
  type MhrClipAction
} from "./mhr-action-contract";
import { createMhrActionPoseEvidence, describeMhrActionPoseEvidence } from "./mhr-action-evidence";
import {
  createMhrActionExecution,
  transitionMhrActionExecution,
  type MhrActionExecution
} from "./mhr-action-execution";
import { serializeMhrActionDiagnosticReport } from "./mhr-action-diagnostic-report";
import {
  MHR_MOTION_DOCUMENT_MAX_BYTES,
  parseMhrMotionDocument,
  serializeMhrMotionDocument
} from "./mhr-motion-document";
import {
  MHR_ACTION_REGISTRY_MAX_BYTES,
  parseMhrActionRegistry,
  serializeMhrActionRegistry
} from "./mhr-action-registry-document";
import {
  loadMhrActionRegistryLocally,
  saveMhrActionRegistryLocally
} from "./mhr-action-registry-storage";

const MHR_ACTION_LABELS: Record<string, string> = {
  IDLE: "待机", WALK: "行走", TURN: "转身", SIT: "坐下",
  STAND: "站立", WAVE: "挥手", LOOK: "观察",
};
const MHR_EXECUTION_STATUS_LABELS: Record<string, string> = {
  queued: "排队中", running: "执行中", paused: "已暂停",
  completed: "已完成", failed: "失败", cancelled: "已取消",
};
const MHR_TRANSFORM_CHANNEL_LABELS: Record<string, string> = {
  translation_x: "平移 X",
  translation_y: "平移 Y",
  translation_z: "平移 Z",
  rotation_euler_x: "欧拉旋转 X",
  rotation_euler_y: "欧拉旋转 Y",
  rotation_euler_z: "欧拉旋转 Z",
  log2_scale: "log₂ 统一缩放",
};
const MHR_API_BASE = resolveMhrApiBase(import.meta.env.VITE_MHR_API_URL);
const NEUTRAL_REQUEST = {
  identity_coeffs: Array(45).fill(0),
  model_parameters: Array(204).fill(0),
  face_expr_coeffs: Array(72).fill(0)
};

export type MhrViewportActionRequest = { requestId: string; action: string } | null;
export type MhrSimulationPoseQuality = {
  parameterFitStatus: string;
  readbackStatus: string;
  meshStatus: string;
  transactionStatus: MhrMeshTransactionReport["status"] | "not_run";
  rejectionReasons: string[];
  calibrated: false;
  displacementRmsM: number | null;
  displacementMaxM: number | null;
  staleOrCancelled: boolean;
};

export type MhrSimulationPoseResult = {
  requestId: string;
  status: "applied" | "failed";
  solve?: MhrPoseSolveResult;
  roundTrip?: MhrPoseRoundTripMetrics;
  quality?: MhrSimulationPoseQuality;
  detail?: string;
};
export type MhrNativeViewportProps = {
  simulationPoseRequest?: MhrSimulationPoseRequest | null;
  onSimulationPoseResult?: (result: MhrSimulationPoseResult) => void;
  actionRequest?: MhrViewportActionRequest;
  onActionExecution?: (execution: MhrActionExecution) => void;
  storageNamespace?: string;
  registrySync?: {
    load: (modelFamily: string) => Promise<{ document: string; revision: number } | null>;
    save: (modelFamily: string, document: string) => Promise<number>;
  };
  skeletonSyncKey?: string | null;
  onSkeletonFrame?: (skeleton: MhrGlobalSkeleton) => void;
  onPoseParameters?: (parameters: MhrPoseParameter[]) => void;
};

export default function MhrNativeViewport({
  actionRequest = null,
  onActionExecution,
  storageNamespace = "local",
  registrySync,
  skeletonSyncKey = null,
  onSkeletonFrame,
  onPoseParameters,
  simulationPoseRequest = null,
  onSimulationPoseResult
}: MhrNativeViewportProps) {
  const hostRef = useRef<HTMLDivElement>(null);
  const latestSkeletonRef = useRef<MhrGlobalSkeleton | null>(null);
  const skeletonOverlayRef = useRef<MhrSkeletonOverlay | null>(null);
  const showSkeletonOverlayRef = useRef(false);
  const [showSkeletonOverlay, setShowSkeletonOverlay] = useState(false);
  const [surfaceBoundsAudit, setSurfaceBoundsAudit] = useState<MhrSkeletonSurfaceBoundsAudit | null>(null);
  const surfaceBoundsAuditLastUpdateRef = useRef(0);
  const skeletonFrameCallbackRef = useRef(onSkeletonFrame);
  skeletonFrameCallbackRef.current = onSkeletonFrame;
  const publishSkeletonFrame = (skeleton: MhrGlobalSkeleton) => {
    latestSkeletonRef.current = skeleton;
    const now = performance.now();
    if (surfaceBoundsAuditLastUpdateRef.current === 0 || now - surfaceBoundsAuditLastUpdateRef.current >= 200) {
      surfaceBoundsAuditLastUpdateRef.current = now;
      const meshBounds = surfaceRef.current?.mesh.geometry.boundingBox;
      if (meshBounds) {
        try {
          setSurfaceBoundsAudit(auditMhrSkeletonSurfaceBounds(skeleton, meshBounds));
        } catch {
          setSurfaceBoundsAudit(null);
        }
      } else {
        setSurfaceBoundsAudit(null);
      }
    }
    try {
      skeletonOverlayRef.current?.update(skeleton);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "MHR 骨架叠加层更新失败");
    }
    skeletonFrameCallbackRef.current?.(skeleton);
  };
  useEffect(() => {
    if (skeletonSyncKey && latestSkeletonRef.current) {
      skeletonFrameCallbackRef.current?.(latestSkeletonRef.current);
    }
  }, [skeletonSyncKey]);
  const [status, setStatus] = useState("正在连接 MHR 运行服务");
  const [error, setError] = useState("");
  const [vertexCount, setVertexCount] = useState(0);
  const [retryRevision, setRetryRevision] = useState(0);
  const [expressions, setExpressions] = useState<string[]>([]);
  const [modelFamily, setModelFamily] = useState("");
  const [rigJointCount, setRigJointCount] = useState(0);
  const [jointInspection, setJointInspection] = useState<MhrJointInspection[]>([]);
  const [selectedJointIndex, setSelectedJointIndex] = useState(0);
  const [selectedExpression, setSelectedExpression] = useState("");
  const [identityCoefficients, setIdentityCoefficients] = useState<number[]>(Array(45).fill(0));
  const [selectedIdentityIndex, setSelectedIdentityIndex] = useState(0);
  const [identityValue, setIdentityValue] = useState(0);
  const [identityRange, setIdentityRange] = useState({ min: -3, max: 3 });
  const [expressionValue, setExpressionValue] = useState(0);
  const [expressionCoefficients, setExpressionCoefficients] = useState<number[]>(Array(72).fill(0));
  const [poseParameters, setPoseParameters] = useState<MhrPoseParameter[]>([]);
  const [poseLimits, setPoseLimits] = useState<MhrPoseParameterLimit[]>([]);
  const [selectedPoseIndex, setSelectedPoseIndex] = useState(0);
  const [poseValue, setPoseValue] = useState(0);
  const [poseCoefficients, setPoseCoefficients] = useState<number[]>(Array(204).fill(0));
  const poseCoefficientsRef = useRef(poseCoefficients);
  poseCoefficientsRef.current = poseCoefficients;
  const identityCoefficientsRef = useRef(identityCoefficients);
  identityCoefficientsRef.current = identityCoefficients;
  const expressionCoefficientsRef = useRef(expressionCoefficients);
  expressionCoefficientsRef.current = expressionCoefficients;
  const [poseSensitivityResult, setPoseSensitivityResult] = useState<MhrPoseSensitivityResponse | null>(null);
  const [runningPoseSensitivity, setRunningPoseSensitivity] = useState(false);
  const selectedJointInspection = jointInspection[selectedJointIndex] ?? null;
  const [surfaceReady, setSurfaceReady] = useState(false);
  const [safetyState, setSafetyState] = useState<"ready" | "paused" | "stopped">("ready");
  const [applyingExpression, setApplyingExpression] = useState(false);
  const [applyingPose, setApplyingPose] = useState(false);
  const [applyingIdentity, setApplyingIdentity] = useState(false);
  const [requireMeshEvidence, setRequireMeshEvidence] = useState(true);
  const requireMeshEvidenceRef = useRef(true);
  requireMeshEvidenceRef.current = requireMeshEvidence;
  const [simulationQuality, setSimulationQuality] = useState<MhrSimulationPoseQuality | null>(null);
  const [motionFrames, setMotionFrames] = useState<MhrMotionFrame[]>([{
    timeMs: 0,
    identityCoeffs: Array(45).fill(0),
    modelParameters: Array(204).fill(0),
    faceExpressionCoeffs: Array(72).fill(0)
  }]);
  const [motionDurationMs, setMotionDurationMs] = useState(2000);
  const [captureTimeMs, setCaptureTimeMs] = useState(1000);
  const [selectedMotionKeyframeTime, setSelectedMotionKeyframeTime] = useState(0);
  const [importingMotionClip, setImportingMotionClip] = useState(false);
  const motionImportInputRef = useRef<HTMLInputElement>(null);
  const actionRegistryImportInputRef = useRef<HTMLInputElement>(null);
  const [timelinePositionMs, setTimelinePositionMs] = useState(0);
  const [playbackState, setPlaybackState] = useState<MhrMotionPlaybackState>("stopped");
  const [motionInferenceBusy, setMotionInferenceBusy] = useState(false);
  const [motionClipRevision, setMotionClipRevision] = useState(0);
  const [actionBindings, setActionBindings] = useState<Partial<Record<MhrClipAction, MhrActionBinding>>>({});
  const [registryStorageStatus, setRegistryStorageStatus] = useState("REGISTRY NOT LOADED");
  const registrySyncRef = useRef(registrySync);
  registrySyncRef.current = registrySync;
  const [bindingAction, setBindingAction] = useState<MhrClipAction>("WALK");
  const [bindingReviewer, setBindingReviewer] = useState("");
  const [bindingNotes, setBindingNotes] = useState("");
  const [bindingSemanticFeaturesJson, setBindingSemanticFeaturesJson] = useState("");
  const [calibrationJointNames, setCalibrationJointNames] = useState<string[]>([]);
  const [calibrationFeatureId, setCalibrationFeatureId] = useState("");
  const [calibrationFeatureKind, setCalibrationFeatureKind] = useState<"relative_joint_axis_excursion_m" | "relative_joint_axis_path_length_m">("relative_joint_axis_excursion_m");
  const [calibrationJointName, setCalibrationJointName] = useState("");
  const [calibrationReferenceJointName, setCalibrationReferenceJointName] = useState("");
  const [calibrationFeatureAxis, setCalibrationFeatureAxis] = useState<"x" | "y" | "z">("x");
  const [calibrationExpectedMin, setCalibrationExpectedMin] = useState("");
  const [calibrationExpectedMax, setCalibrationExpectedMax] = useState("");
  const [bindingLoop] = useState<"once">("once");
  const [activeExecution, setActiveExecution] = useState<MhrActionExecution | null>(null);
  const handledRequestRef = useRef<string | null>(null);
  const playbackClipRevisionRef = useRef(-1);
  const finalPoseEvidenceRef = useRef<ReturnType<typeof createMhrActionPoseEvidence> | null>(null);
  const actionSkeletonSamplesRef = useRef<MhrSkeletonMotionSample[]>([]);
  const actionSkeletonSamplesDecimatedRef = useRef(false);
  const playbackControllerRef = useRef<MhrMotionPlaybackController | null>(null);
  const surfaceRef = useRef<MhrNativeSurfaceController | null>(null);
  const handledSimulationPoseRequestRef = useRef<string | null>(null);
  const simulationPoseAbortRef = useRef<AbortController | null>(null);
  const simulationPoseResultCallbackRef = useRef(onSimulationPoseResult);
  useEffect(() => { onPoseParameters?.(poseParameters); }, [poseParameters, onPoseParameters]);
  simulationPoseResultCallbackRef.current = onSimulationPoseResult;

  useEffect(() => {
    const request = simulationPoseRequest;
    if (!request || handledSimulationPoseRequestRef.current === request.requestId ||
        !surfaceReady || poseParameters.length !== 204) return;
    if (typeof request.requestId !== "string" || !request.requestId.trim()) return;
    handledSimulationPoseRequestRef.current = request.requestId;
    const surface = surfaceRef.current;
    const publishResult = (result: MhrSimulationPoseResult) => {
      simulationPoseResultCallbackRef.current?.(result);
    };
    if (!surface || surface.state !== "ready" || safetyState !== "ready") {
      const detail = "MHR 表面未就绪或安全状态不允许应用模拟姿态";
      setError(detail);
      publishResult({ requestId: request.requestId, status: "failed", detail });
      return;
    }
    const controller = new AbortController();
    simulationPoseAbortRef.current?.abort();
    simulationPoseAbortRef.current = controller;
    const meshBaseline = surface.snapshotVertexPositions();
    setSimulationQuality(null);
    setApplyingPose(true);
    void (async () => {
      try {
        const bridge = await applyMhrSimulationPoseToSurface({
          parameters: poseParameters,
          targetRest: request.targetRest,
          targetCurrent: request.targetCurrent,
          baseline: poseCoefficientsRef.current,
          identityCoefficients: identityCoefficientsRef.current,
          expressionCoefficients: expressionCoefficientsRef.current,
          signal: controller.signal,
          baselineVertices: meshBaseline,
          requireMeshDeformationEvidence: requireMeshEvidenceRef.current,
          isStale: () => controller.signal.aborted || simulationPoseAbortRef.current !== controller || surface.state !== "ready",
          meshTransaction: {
            captureSnapshot: () => {
              if (!meshBaseline) throw new Error("缺少可恢复的 MHR 网格位置快照，已阻止变形");
              return meshBaseline;
            },
            applyCandidate: (deformResponse) => surface.applyDeformedVertices(deformResponse),
            rollbackCandidate: (snapshot) => {
              if (!(snapshot instanceof Float32Array)) throw new Error("缺少可恢复的 Float32 网格快照");
              surface.restoreVertexPositions(snapshot);
            }
          },
          deform: (deformRequest, options) =>
            surface.deform(deformRequest, { ...options, commit: false })
        });
        if (controller.signal.aborted || simulationPoseAbortRef.current !== controller) return;
        const { solve, roundTrip, response, readbackFit, meshDeformation, meshTransaction } = bridge;
        const quality: MhrSimulationPoseQuality = {
          parameterFitStatus: "fit_accepted",
          readbackStatus: readbackFit.verdict,
          meshStatus: meshDeformation.status,
          transactionStatus: meshTransaction.status,
          rejectionReasons: [],
          calibrated: false,
          displacementRmsM: meshDeformation.displacement_rms_m,
          displacementMaxM: meshDeformation.displacement_max_m,
          staleOrCancelled: false
        };
        setSimulationQuality(quality);
        publishSkeletonFrame(response.skeleton);
        setPoseCoefficients(solve.model_parameters);
        setPoseValue(solve.model_parameters[selectedPoseIndex] ?? 0);
        setError("");
        setStatus(`模拟姿态已通过回读门禁 · 参数拟合 RMS ${solve.residual_rms.toFixed(5)} · 网格证据 ${meshDeformation.status} · 事务 ${meshTransaction.status}`);
        publishResult({ requestId: request.requestId, status: "applied", solve, roundTrip, quality });
      } catch (cause) {
        const severeRollback = cause instanceof MhrMeshRollbackError;
        if (controller.signal.aborted && !severeRollback) {
          setSimulationQuality({
            parameterFitStatus: "cancelled",
            readbackStatus: "not_performed",
            meshStatus: "rolled_back_or_not_committed",
            transactionStatus: "rolled_back",
            rejectionReasons: ["request_aborted"],
            calibrated: false,
            displacementRmsM: null,
            displacementMaxM: null,
            staleOrCancelled: true
          });
          return;
        }
        const rejection = cause instanceof MhrPoseFitRejectedError ? cause : null;
        const staleOrCancelled = rejection?.code === "stale_response_after_stop";
        const detail = cause instanceof Error ? cause.message : "模拟姿态映射到 MHR 失败";
        const quality: MhrSimulationPoseQuality = {
          parameterFitStatus: rejection?.code === "solve_fit_rejected"
            ? "rejected"
            : rejection?.solve ? "accepted" : "not_performed",
          readbackStatus: rejection?.code === "readback_fit_rejected"
            ? "rejected"
            : rejection?.readback ? "measured" : "not_performed",
          meshStatus: rejection?.reasons.find((reason) =>
            ["baseline_missing", "not_deformed", "vertex_count_mismatch", "mesh_decode_failed"].includes(reason)
          ) ?? (severeRollback ? "rollback_failed" : "rejected_or_not_verified"),
          transactionStatus: rejection?.meshTransaction?.status ?? (severeRollback ? "rollback_failed" : "not_run"),
          rejectionReasons: rejection?.reasons ?? [detail],
          calibrated: false,
          displacementRmsM: null,
          displacementMaxM: null,
          staleOrCancelled
        };
        setSimulationQuality(quality);
        setError(severeRollback ? `严重网格事务错误：${detail}` : detail);
        setStatus(severeRollback
          ? "候选网格拒绝且回滚失败，禁止视为成功"
          : "模拟姿态未通过安全门禁，候选网格已丢弃或回滚");
        publishResult({ requestId: request.requestId, status: "failed", detail, quality });
      } finally {
        if (simulationPoseAbortRef.current === controller) {
          simulationPoseAbortRef.current = null;
          setApplyingPose(false);
        }
      }
    })();
    return () => {
      controller.abort();
      if (simulationPoseAbortRef.current === controller) {
        simulationPoseAbortRef.current = null;
        setApplyingPose(false);
      }
    };
  }, [simulationPoseRequest?.requestId, surfaceReady, poseParameters.length, safetyState]);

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
    setSurfaceBoundsAudit(null);
    surfaceBoundsAuditLastUpdateRef.current = 0;
    setSafetyState("ready");
    setExpressions([]);
    setModelFamily("");
    setRigJointCount(0);
    setJointInspection([]);
    setSelectedJointIndex(0);
    setPoseParameters([]);
    setPoseLimits([]);
    setPoseCoefficients(Array(204).fill(0));
    setExpressionCoefficients(Array(72).fill(0));
    setIdentityCoefficients(Array(45).fill(0));
    setError("");

    const animate = () => {
      animationFrame = window.requestAnimationFrame(animate);
      controls.update();
      renderer.render(scene, camera);
    };
    animate();

    void (async () => {
      try {
        const healthResponse = await fetch(`${MHR_API_BASE}/health`, {
          signal: abort.signal,
          headers: { Accept: "application/json" }
        });
        if (!healthResponse.ok) {
          throw new Error(`MHR health request failed with HTTP ${healthResponse.status}`);
        }
        const health = await healthResponse.json() as {
          status?: unknown;
          ready?: unknown;
          error?: { code?: unknown; message?: unknown };
        };
        assertMhrRuntimeReady(health);
        await surface.initialize({ signal: abort.signal });
        const [metadataResponse, response] = await Promise.all([
          fetch(`${MHR_API_BASE}/api/v1/metadata`, { signal: abort.signal, headers: { Accept: "application/json" } }),
          surface.deform(NEUTRAL_REQUEST, { signal: abort.signal })
        ]);
        if (!metadataResponse.ok) throw new Error(`MHR metadata request failed with HTTP ${metadataResponse.status}`);
        const metadata = await metadataResponse.json() as {
          model_family?: unknown;
          rig_skeleton_available?: unknown;
          rig_joint_count?: unknown;
          rig_joints?: unknown;
          face_expression_names?: unknown;
          identity_coefficient_count?: unknown;
          identity_coefficient_range?: unknown;
          pose_metadata_available?: unknown;
          pose_parameters?: unknown;
        };
        const rigMetadata = validateMhrRigMetadata(metadata);
        if (!Array.isArray(metadata.face_expression_names) || metadata.face_expression_names.length !== 72 ||
            !metadata.face_expression_names.every((name) => typeof name === "string")) {
          throw new Error("MHR runtime returned invalid facial expression metadata");
        }
        const identityRange = metadata.identity_coefficient_range as { min?: unknown; max?: unknown } | undefined;
        if (metadata.identity_coefficient_count !== 45 || !identityRange ||
            typeof identityRange.min !== "number" || typeof identityRange.max !== "number" ||
            !Number.isFinite(identityRange.min) || !Number.isFinite(identityRange.max) ||
            identityRange.min >= identityRange.max) {
          throw new Error("MHR runtime returned invalid identity coefficient metadata");
        }
        const poses = metadata.pose_metadata_available === true
          ? validateMhrPoseInfluenceMetadata(metadata.pose_parameters, rigMetadata)
          : [];

        if (disposed || !response) return;
        if (typeof metadata.model_family !== "string" || !metadata.model_family.trim()) {
          throw new Error("MHR runtime returned invalid model family metadata");
        }
        setModelFamily(metadata.model_family);
        setRigJointCount(rigMetadata.rig_joint_count);
        setJointInspection(buildMhrJointInspection(rigMetadata, poses));
        setSelectedJointIndex(0);
        setExpressions(metadata.face_expression_names as string[]);
        setSelectedExpression((metadata.face_expression_names as string[])[0]);
        setIdentityRange(identityRange as { min: number; max: number });
        if (metadata.pose_metadata_available === true) {
          setPoseParameters(poses as MhrPoseParameter[]);
          setPoseLimits((poses as MhrPoseParameter[]).map((parameter) => ({
            bounded: parameter.bounded,
            min: parameter.min,
            max: parameter.max
          })));
          setSelectedPoseIndex(0);
        }
        if (metadata.pose_metadata_available === true) {
          const runtimePoseLimits = (poses as MhrPoseParameter[]).map((parameter) => ({
            bounded: parameter.bounded,
            min: parameter.min,
            max: parameter.max
          }));
          const validationMetadata = {
            modelFamily: metadata.model_family,
            identityMin: (identityRange as { min: number; max: number }).min,
            identityMax: (identityRange as { min: number; max: number }).max,
            poseLimits: runtimePoseLimits
          };
          try {
            let restoredDocument: string | null = null;
            let restoredRevision: number | null = null;
            try {
              const remote = await registrySyncRef.current?.load(metadata.model_family);
              if (remote) {
                restoredDocument = remote.document;
                restoredRevision = remote.revision;
              }
            } catch (remoteError) {
              if (!disposed) setRegistryStorageStatus("云端注册表不可用 · 正在尝试本地副本");
            }
            if (!restoredDocument) {
              restoredDocument = await loadMhrActionRegistryLocally(storageNamespace, metadata.model_family, window.indexedDB);
            }
            if (restoredDocument) {
              const restored = parseMhrActionRegistry(restoredDocument, validationMetadata);
              if (!disposed) {
                setActionBindings(restored);
                setRegistryStorageStatus(`${restoredRevision === null ? "本地" : "云端"} 注册表已恢复 · ${Object.keys(restored).length} 个动作绑定`);
              }
              let localRestoreStatus = "本地副本已保存";
              try {
                await saveMhrActionRegistryLocally(storageNamespace, metadata.model_family, restoredDocument, window.indexedDB);
              } catch {
                localRestoreStatus = "本地副本不可用";
              }
              if (!disposed && restoredRevision !== null && localRestoreStatus !== "本地副本已保存") {
                setRegistryStorageStatus(`云端注册表已恢复 · ${localRestoreStatus}`);
              }
              if (restoredRevision === null && registrySyncRef.current) {
                try {
                  const revision = await registrySyncRef.current.save(
                    metadata.model_family,
                    serializeMhrActionRegistry(restored, validationMetadata)
                  );
                  if (!disposed) setRegistryStorageStatus(`云端注册表已同步 · 版本 ${revision}`);
                } catch {
                  if (!disposed) setRegistryStorageStatus("本地注册表已恢复 · 等待云端同步");
                }
              }
            } else if (!disposed) {
              setRegistryStorageStatus("没有已保存的动作注册表");
            }
          } catch (storageError) {
            if (!disposed) {
              setRegistryStorageStatus("注册表恢复失败 · 请导入 JSON 备份");
              setError(storageError instanceof Error ? storageError.message : "动作注册表恢复失败");
            }
          }
        }
        const geometry = surface.mesh.geometry;
        geometry.computeBoundingBox();
        const bounds = geometry.boundingBox;
        if (!bounds) throw new Error("MHR 返回的几何体缺少可测量边界");
        const size = bounds.getSize(new THREE.Vector3());
        const center = bounds.getCenter(new THREE.Vector3());
        const scale = 1.75 / Math.max(size.y, size.x, size.z, 0.001);
        surface.mesh.scale.setScalar(scale);
        surface.mesh.position.set(-center.x * scale, -bounds.min.y * scale, -center.z * scale);
        controls.target.set(0, 0.9, 0);
        controls.update();
        skeletonOverlayRef.current?.dispose();
        const skeletonOverlay = new MhrSkeletonOverlay(response.skeleton);
        skeletonOverlay.group.visible = showSkeletonOverlayRef.current;
        surface.mesh.add(skeletonOverlay.group);
        skeletonOverlayRef.current = skeletonOverlay;
        publishSkeletonFrame(response.skeleton);
        setVertexCount(response.vertex_count);
        setSurfaceReady(true);
        setSafetyState("ready");
        setStatus("MHR 原生表面已就绪 · 中性姿态");
      } catch (cause) {
        if (disposed || abort.signal.aborted) return;
        const detail = cause instanceof Error ? cause.message : "未知运行时错误";
        setError(detail);
        setStatus("MHR 运行服务或模型资产不可用");
      }
    })();

    return () => {
      disposed = true;
      playbackControllerRef.current?.dispose();
      playbackControllerRef.current = null;
      abort.abort();
      window.cancelAnimationFrame(animationFrame);
      observer.disconnect();
      controls.dispose();
      if (skeletonOverlayRef.current) {
        surface.mesh.remove(skeletonOverlayRef.current.group);
        skeletonOverlayRef.current.dispose();
        skeletonOverlayRef.current = null;
      }
      if (surfaceRef.current === surface) surfaceRef.current = null;
      surface.dispose();
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, [retryRevision]);


  const applyExpression = async () => {
    const surface = surfaceRef.current;
    const index = expressions.indexOf(selectedExpression);
    if (!surface || surface.state !== "ready" || safetyState !== "ready" || !surfaceReady || index < 0 || applyingExpression || applyingPose || applyingIdentity) return;
    const coefficients = [...expressionCoefficients];
    coefficients[index] = expressionValue;
    setApplyingExpression(true);
    try {
      const result = await surface.deform({
        ...NEUTRAL_REQUEST,
        identity_coeffs: identityCoefficients,
        model_parameters: poseCoefficients,
        face_expr_coeffs: coefficients
      });
      if (result) {
        publishSkeletonFrame(result.skeleton);
        setExpressionCoefficients(coefficients);
        setStatus(`面部表情 · ${selectedExpression} · ${expressionValue.toFixed(2)}`);
      }
    } catch (cause) {
      const detail = cause instanceof Error ? cause.message : "表情推理失败";
      setError(detail);
      setStatus("面部表情更新失败");
    } finally {
      setApplyingExpression(false);
    }
  };

  const applyPoseParameter = async () => {
    const surface = surfaceRef.current;
    const parameter = poseParameters[selectedPoseIndex];
    if (!surface || surface.state !== "ready" || safetyState !== "ready" || !surfaceReady || !parameter || !parameter.bounded || applyingPose || applyingExpression || applyingIdentity) return;
    const coefficients = [...poseCoefficients];
    coefficients[selectedPoseIndex] = poseValue;
    setApplyingPose(true);
    try {
      const result = await surface.deform({
        ...NEUTRAL_REQUEST,
        identity_coeffs: identityCoefficients,
        model_parameters: coefficients,
        face_expr_coeffs: expressionCoefficients
      });
      if (result) {
        publishSkeletonFrame(result.skeleton);
        setPoseCoefficients(coefficients);
        setStatus(`姿态参数 · ${parameter.name} · ${poseValue.toFixed(2)}`);
      }
    } catch (cause) {
      const detail = cause instanceof Error ? cause.message : "姿态推理失败";
      setError(detail);
      setStatus("姿态参数更新失败");
    } finally {
      setApplyingPose(false);
    }
  };

  const applyIdentity = async () => {
    const surface = surfaceRef.current;
    if (!surface || surface.state !== "ready" || safetyState !== "ready" || !surfaceReady || applyingIdentity || applyingExpression || applyingPose) return;
    const coefficients = [...identityCoefficients];
    coefficients[selectedIdentityIndex] = identityValue;
    setApplyingIdentity(true);
    try {
      const result = await surface.deform({
        ...NEUTRAL_REQUEST,
        identity_coeffs: coefficients,
        model_parameters: poseCoefficients,
        face_expr_coeffs: expressionCoefficients
      });
      if (result) {
        publishSkeletonFrame(result.skeleton);
        setIdentityCoefficients(coefficients);
        setStatus(`身份/体型系数 · ${selectedIdentityIndex + 1} · ${identityValue.toFixed(2)}`);
      }
    } catch (cause) {
      const detail = cause instanceof Error ? cause.message : "身份/体型推理失败";
      setError(detail);
      setStatus("身份/体型更新失败");
    } finally {
      setApplyingIdentity(false);
    }
  };


  const captureMotionKeyframe = () => {
    if (!surfaceReady || playbackState === "playing" || motionInferenceBusy || applyingIdentity || applyingPose || applyingExpression) return;
    playbackControllerRef.current?.dispose();
    playbackControllerRef.current = null;
    playbackClipRevisionRef.current = -1;
    setMotionClipRevision((revision) => revision + 1);
    const frame: MhrMotionFrame = {
      timeMs: captureTimeMs,
      identityCoeffs: [...identityCoefficients],
      modelParameters: [...poseCoefficients],
      faceExpressionCoeffs: [...expressionCoefficients]
    };
    setMotionFrames((existing) => {
      const next = [...existing.filter((item) => item.timeMs !== frame.timeMs), frame]
        .sort((left, right) => left.timeMs - right.timeMs);
      return next;
    });
    setSelectedMotionKeyframeTime(captureTimeMs);
    setTimelinePositionMs(captureTimeMs);
    setStatus(`已采集动作关键帧 · ${(captureTimeMs / 1000).toFixed(2)} 秒`);
  };

  const playMotion = () => {
    const surface = surfaceRef.current;
    if (motionInferenceBusy || safetyState !== "ready" || surfaceRef.current?.state !== "ready") return;
    if (playbackControllerRef.current && playbackClipRevisionRef.current === motionClipRevision) {
      setError("");
      playbackControllerRef.current.play();
      setPlaybackState(playbackControllerRef.current.state);
      return;
    }
    if (!surface || !surfaceReady || poseLimits.length !== 204 || motionFrames.length < 2) {
      setError("播放前至少采集两个关键帧，并加载完整的 MHR 姿态元数据");
      return;
    }
    const clip = { version: 1 as const, durationMs: motionDurationMs, keyframes: motionFrames };
    try {
      validateMhrMotionClip(clip, {
        identityMin: identityRange.min,
        identityMax: identityRange.max,
        poseLimits
      });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "动作片段校验失败");
      return;
    }
    playbackControllerRef.current?.dispose();
    const controller = new MhrMotionPlaybackController(
      clip,
      async (sample, signal) => {
        setMotionInferenceBusy(true);
        try {
          const result = await surface.deform({
            identity_coeffs: sample.identity_coeffs,
            model_parameters: sample.model_parameters,
            face_expr_coeffs: sample.face_expr_coeffs
          }, { signal });
          if (!result && !signal.aborted) throw new Error("MHR surface did not accept the motion frame");
          if (signal.aborted || !result) return;
          publishSkeletonFrame(result.skeleton);
          setIdentityCoefficients(sample.identity_coeffs);
          setPoseCoefficients(sample.model_parameters);
          setExpressionCoefficients(sample.face_expr_coeffs);
          setIdentityValue(sample.identity_coeffs[selectedIdentityIndex] ?? 0);
          setPoseValue(sample.model_parameters[selectedPoseIndex] ?? 0);
          const expressionIndex = expressions.indexOf(selectedExpression);
          setExpressionValue(expressionIndex >= 0 ? sample.face_expr_coeffs[expressionIndex] ?? 0 : 0);
          setTimelinePositionMs(sample.timeMs);
        } finally {
          setMotionInferenceBusy(false);
        }
      },
      {
        requestFrame: (callback) => window.requestAnimationFrame(callback),
        cancelFrame: (handle) => window.cancelAnimationFrame(handle),
        now: () => performance.now()
      },
      {
        minDispatchIntervalMs: 80,
        onError: (cause) => {
          setError(cause instanceof Error ? cause.message : "MHR 动作播放失败");
          playbackControllerRef.current?.stop();
          setPlaybackState("stopped");
        },
        onComplete: () => {
          setPlaybackState("stopped");
          setStatus("MHR 动作播放完成 · 已应用末帧");
        }
      }
    );
    playbackControllerRef.current = controller;
    playbackClipRevisionRef.current = motionClipRevision;
    setError("");
    setTimelinePositionMs(0);
    controller.play();
    setPlaybackState(controller.state);
  };

  const pauseMotion = () => {
    const controller = playbackControllerRef.current;
    if (!controller) return;
    controller.pause();
    setTimelinePositionMs(controller.elapsedMs);
    setPlaybackState(controller.state);
  };

  const stopMotion = () => {
    playbackControllerRef.current?.stop();
    setTimelinePositionMs(0);
    setPlaybackState("stopped");
  };

  const selectMotionKeyframe = (frame: MhrMotionFrame) => {
    if (playbackState === "playing" || motionInferenceBusy) return;
    setSelectedMotionKeyframeTime(frame.timeMs);
    setCaptureTimeMs(frame.timeMs);
  };

  const deleteSelectedMotionKeyframe = () => {
    if (selectedMotionKeyframeTime === 0 || playbackState === "playing" || motionInferenceBusy) return;
    playbackControllerRef.current?.dispose();
    playbackControllerRef.current = null;
    playbackClipRevisionRef.current = -1;
    setMotionClipRevision((revision) => revision + 1);
    setMotionFrames((frames) => frames.filter((frame) => frame.timeMs !== selectedMotionKeyframeTime));
    setSelectedMotionKeyframeTime(0);
    setCaptureTimeMs(0);
    setStatus("已删除动作关键帧");
  };

  const exportMotionClip = () => {
    if (motionFrames.length < 2 || !modelFamily || poseLimits.length !== 204) return;
    try {
      const clip = { version: 1 as const, durationMs: motionDurationMs, keyframes: motionFrames };
      const validation = {
        identityMin: identityRange.min,
        identityMax: identityRange.max,
        poseLimits,
        poseParameterNames: poseParameters.map((parameter) => parameter.name),
        faceExpressionNames: expressions
      };
      validateMhrMotionClip(clip, validation);
      const json = serializeMhrMotionDocument(clip, modelFamily, validation);
      const blob = new Blob([json], { type: "application/json;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `mhr-motion-${new Date().toISOString().replace(/[:.]/g, "-")}.json`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setError("");
      setStatus("已导出 MHR 动作 JSON");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "动作导出失败");
    }
  };

  const exportActionRegistry = () => {
    if (!modelFamily || poseLimits.length !== 204) return;
    try {
      const json = serializeMhrActionRegistry(actionBindings, {
        modelFamily,
        identityMin: identityRange.min,
        identityMax: identityRange.max,
        poseLimits
      });
      const blob = new Blob([json], { type: "application/json;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `mhr-action-registry-${new Date().toISOString().replace(/[:.]/g, "-")}.json`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setError("");
      setStatus("已导出 MHR 动作注册表");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "动作注册表导出失败");
    }
  };

  const exportActionDiagnosticReport = () => {
    if (!activeExecution || activeExecution.status !== "completed" || !modelFamily) return;
    try {
      const json = serializeMhrActionDiagnosticReport(activeExecution, modelFamily);
      const blob = new Blob([json], { type: "application/json;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `mhr-action-diagnostic-${activeExecution.action.toLowerCase()}-${new Date().toISOString().replace(/[:.]/g, "-")}.json`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setError("");
      setStatus("已导出本次 MHR 动作诊断报告");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "动作诊断报告导出失败");
    }
  };

  const importActionRegistry = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file || importingMotionClip) return;
    if (file.size > MHR_ACTION_REGISTRY_MAX_BYTES) {
      setError("MHR 动作注册表超过 8 MiB 导入限制");
      return;
    }
    setImportingMotionClip(true);
    try {
      if (!modelFamily || poseLimits.length !== 204) throw new Error("Complete MHR model metadata is required before registry import");
      const source = await file.text();
      const bindings = parseMhrActionRegistry(source, {
        modelFamily,
        identityMin: identityRange.min,
        identityMax: identityRange.max,
        poseLimits
      });
      playbackControllerRef.current?.dispose();
      playbackControllerRef.current = null;
      setActionBindings(bindings);
      let persistenceError: string | null = null;
      try {
        const json = serializeMhrActionRegistry(bindings, {
          modelFamily,
          identityMin: identityRange.min,
          identityMax: identityRange.max,
          poseLimits
        });
        let localStatus = "本地保存失败";
        try {
          await saveMhrActionRegistryLocally(storageNamespace, modelFamily, json, window.indexedDB);
          localStatus = "本地已保存";
        } catch {
          // Cloud persistence remains independent of browser storage availability.
        }
        let cloudStatus = "未配置云端同步";
        if (registrySyncRef.current) {
          try {
            const revision = await registrySyncRef.current.save(modelFamily, json);
            cloudStatus = `云端版本 ${revision}`;
          } catch {
            cloudStatus = "云端同步失败";
          }
        }
        setRegistryStorageStatus(`${localStatus} · ${cloudStatus} · ${Object.keys(bindings).length} 个动作绑定`);
      } catch (storageError) {
        setRegistryStorageStatus("本地保存失败 · 请导出 JSON 备份");
        persistenceError = storageError instanceof Error ? storageError.message : "本地动作注册表保存失败";
      }
      setError(persistenceError ?? "");
      setStatus(persistenceError
        ? `注册表已导入 · 保存失败 · ${Object.keys(bindings).length} 个动作绑定`
        : `已导入 MHR 动作注册表 · ${Object.keys(bindings).length} 个动作绑定`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "动作注册表导入失败");
    } finally {
      setImportingMotionClip(false);
    }
  };

  const importMotionClip = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file || importingMotionClip) return;
    if (file.size > MHR_MOTION_DOCUMENT_MAX_BYTES) {
      setError("MHR 动作 JSON 超过 8 MiB 导入限制");
      return;
    }
    setImportingMotionClip(true);
    try {
      if (!modelFamily || poseLimits.length !== 204 || poseParameters.length !== 204 || expressions.length !== 72) throw new Error("Complete MHR model metadata is required before import");
      const source = await file.text();
      const clip = parseMhrMotionDocument(source, modelFamily, {
        identityMin: identityRange.min,
        identityMax: identityRange.max,
        poseLimits,
        poseParameterNames: poseParameters.map((parameter) => parameter.name),
        faceExpressionNames: expressions
      });
      playbackControllerRef.current?.dispose();
      playbackControllerRef.current = null;
      playbackClipRevisionRef.current = -1;
      setMotionClipRevision((revision) => revision + 1);
      setMotionDurationMs(clip.durationMs);
      setMotionFrames(clip.keyframes.map((frame) => ({
        timeMs: frame.timeMs,
        identityCoeffs: [...frame.identityCoeffs],
        modelParameters: [...frame.modelParameters],
        faceExpressionCoeffs: [...frame.faceExpressionCoeffs]
      })));
      setSelectedMotionKeyframeTime(0);
      setCaptureTimeMs(0);
      setTimelinePositionMs(0);
      setPlaybackState("stopped");
      setError("");
      setStatus(`已导入 MHR 动作 JSON · ${clip.keyframes.length} 个关键帧`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "动作导入失败");
    } finally {
      setImportingMotionClip(false);
    }
  };

  useEffect(() => {
    if (!actionRequest || handledRequestRef.current === actionRequest.requestId) return;
    handledRequestRef.current = actionRequest.requestId;
    const publish = (execution: MhrActionExecution) => {
      setActiveExecution(execution);
      onActionExecution?.(execution);
    };
    if (actionRequest.action === "PAUSE") {
      const controller = playbackControllerRef.current;
      controller?.pause();
      surfaceRef.current?.pause();
      setSafetyState("paused");
      if (controller) {
        setTimelinePositionMs(controller.elapsedMs);
        setPlaybackState("paused");
      }
      if (activeExecution?.status === "running") {
        publish(transitionMhrActionExecution(activeExecution, "paused", "Paused by user safety command."));
      }
      setStatus("MHR 表面已暂停 · 已阻止所有形变输入");
      return;
    }
    if (actionRequest.action === "RESUME") {
      surfaceRef.current?.resume();
      setSafetyState("ready");
      const controller = playbackControllerRef.current;
      if (controller?.state === "paused") {
        controller.play();
        setPlaybackState("playing");
        if (activeExecution?.status === "paused") {
          publish(transitionMhrActionExecution(activeExecution, "running", "Resumed by user command."));
        }
      } else {
        setPlaybackState("stopped");
      }
      setStatus("MHR 表面已恢复 · 已允许形变输入");
      return;
    }
    if (actionRequest.action === "STOP") {
      playbackControllerRef.current?.stop();
      surfaceRef.current?.stop();
      setSafetyState("stopped");
      setTimelinePositionMs(0);
      setPlaybackState("stopped");
      if (activeExecution && ["queued", "running", "paused"].includes(activeExecution.status)) {
        try {
          publish(transitionMhrActionExecution(activeExecution, "cancelled", "Stopped by user safety command."));
        } catch { /* A stale execution cannot be reopened or transitioned twice. */ }
      }
      setStatus("紧急停止 · MHR 形变已锁定");
      return;
    }
    if (actionRequest.action === "RESET") {
      playbackControllerRef.current?.stop();
      surfaceRef.current?.reset();
      setSafetyState("ready");
      setTimelinePositionMs(0);
      setPlaybackState("stopped");
      setStatus("MHR 表面已重置 · 已恢复手动控制");
      return;
    }
    if (!MHR_CLIP_ACTIONS.includes(actionRequest.action as MhrClipAction)) return;
    const action = actionRequest.action as MhrClipAction;
    const resolution = resolveMhrActionBinding(action, actionBindings, {
      modelFamily,
      identityMin: identityRange.min,
      identityMax: identityRange.max,
      poseLimits
    });
    if (!resolution.available) {
      const unavailable = createMhrActionExecution(actionRequest.requestId, action, "unbound");
      publish(transitionMhrActionExecution(unavailable, "failed", resolution.detail));
      setError(resolution.detail);
      return;
    }
    const surface = surfaceRef.current;
    if (!surface || surface.state !== "ready" || safetyState !== "ready" || !surfaceReady || motionInferenceBusy) {
      const queued = createMhrActionExecution(actionRequest.requestId, action, resolution.binding.clipId);
      publish(transitionMhrActionExecution(queued, "failed", "MHR surface is unavailable, safety-locked, or busy."));
      return;
    }
    if (activeExecution && ["queued", "running", "paused"].includes(activeExecution.status)) {
      publish(transitionMhrActionExecution(activeExecution, "cancelled", "Superseded by a newer action request."));
    }
    playbackControllerRef.current?.dispose();
    const queued = createMhrActionExecution(actionRequest.requestId, action, resolution.binding.clipId);
    const running = transitionMhrActionExecution(queued, "running");
    finalPoseEvidenceRef.current = null;
    actionSkeletonSamplesRef.current = [];
    actionSkeletonSamplesDecimatedRef.current = false;
    setCalibrationJointNames([]);
    setCalibrationJointName("");
    setCalibrationReferenceJointName("");
    publish(running);
    setError("");
    setPlaybackState("playing");
    const controller = new MhrMotionPlaybackController(
      resolution.binding.clip,
      async (sample, signal) => {
        setMotionInferenceBusy(true);
        try {
          const result = await surface.deform({
            identity_coeffs: sample.identity_coeffs,
            model_parameters: sample.model_parameters,
            face_expr_coeffs: sample.face_expr_coeffs
          }, { signal });
          if (!result && !signal.aborted) throw new Error("MHR surface did not accept the action frame");
          if (signal.aborted || !result) return;
          publishSkeletonFrame(result.skeleton);
          const observedSamples = actionSkeletonSamplesRef.current;
          const previousObserved = observedSamples[observedSamples.length - 1];
          if (!previousObserved || sample.timeMs > previousObserved.timeMs) {
            if (observedSamples.length >= 4096) {
              const retained = observedSamples.filter((_, index) => index % 2 === 0);
              observedSamples.splice(0, observedSamples.length, ...retained);
              actionSkeletonSamplesDecimatedRef.current = true;
            }
            observedSamples.push({ timeMs: sample.timeMs, skeleton: result.skeleton });
          } else if (sample.timeMs === previousObserved.timeMs) {
            observedSamples[observedSamples.length - 1] = { timeMs: sample.timeMs, skeleton: result.skeleton };
          }
          if (sample.timeMs >= resolution.binding.clip.durationMs) {
            finalPoseEvidenceRef.current = createMhrActionPoseEvidence(
              action, resolution.binding.clipId, sample.model_parameters, result.skeleton, sample.timeMs
            );
          }
          setIdentityCoefficients(sample.identity_coeffs);
          setPoseCoefficients(sample.model_parameters);
          setExpressionCoefficients(sample.face_expr_coeffs);
          setTimelinePositionMs(sample.timeMs);
        } finally {
          setMotionInferenceBusy(false);
        }
      },
      {
        requestFrame: (callback) => window.requestAnimationFrame(callback),
        cancelFrame: (handle) => window.cancelAnimationFrame(handle),
        now: () => performance.now()
      },
      {
        minDispatchIntervalMs: 80,
        onError: (cause) => {
          setPlaybackState("stopped");
          const detail = cause instanceof Error ? cause.message : "MHR 动作播放失败";
          setError(detail);
          publish(transitionMhrActionExecution(running, "failed", detail));
        },
        onComplete: () => {
          setPlaybackState("stopped");
          const referenceSkeleton = actionSkeletonSamplesRef.current[0]?.skeleton;
          setCalibrationJointNames(referenceSkeleton?.joints.map((joint) => joint.name) ?? []);
          const evidence = finalPoseEvidenceRef.current;
          let motionContinuity: MhrSkeletonMotionAnalysis | undefined;
          let semanticValidation: MhrActionSemanticValidation | undefined;
          let continuityDetail = "";
          let semanticDetail = "";
          try {
            motionContinuity = analyzeMhrSkeletonMotion(actionSkeletonSamplesRef.current, {
              samplesDecimated: actionSkeletonSamplesDecimatedRef.current
            });
          } catch (cause) {
            continuityDetail = cause instanceof Error ? cause.message : "全局骨架轨迹连续性分析失败";
          }
          try {
            semanticValidation = analyzeMhrActionSemanticProfile(
              resolution.binding.semanticProfile, action, modelFamily, actionSkeletonSamplesRef.current,
              { samplesDecimated: actionSkeletonSamplesDecimatedRef.current }
            );
            semanticDetail = "动作语义校准包络：" + semanticValidation.status + "。";
          } catch (cause) {
            semanticDetail = "动作语义校准检查未完成：" + (cause instanceof Error ? cause.message : "未知错误") + "。";
          }
          const detailParts = [
            evidence ? describeMhrActionPoseEvidence(evidence) : "动画已结束，但未采集到最终骨架证据；姿态验证状态未知。",
            motionContinuity
              ? "已采集 " + motionContinuity.sampleCount + " 个真实 Runtime 骨架样本，覆盖 " +
                (motionContinuity.sampledDurationMs / 1000).toFixed(2) + " 秒；运动学连续性分析完成，动作质量仍未验证。"
              : "全局骨架轨迹分析未完成：" + (continuityDetail || "有效样本不足") + "。",
            semanticDetail
          ];
          const detail = detailParts.join(" ");
          setStatus("动作 " + (MHR_ACTION_LABELS[action] ?? action) + " 动画已完成 · 运动学已分析 · 自然度未验证");
          publish({
            ...transitionMhrActionExecution(running, "completed", detail),
            ...(evidence ? { poseEvidence: evidence } : {}),
            ...(motionContinuity ? { motionContinuity } : {}),
            ...(semanticValidation ? { semanticValidation } : {})
          });
        }
      }
    );
    playbackControllerRef.current = controller;
    controller.play();
  }, [actionRequest, actionBindings, modelFamily, identityRange, poseLimits, surfaceReady, safetyState, motionInferenceBusy, activeExecution, onActionExecution]);

  const persistActionBindings = async (
    nextBindings: Partial<Record<MhrClipAction, MhrActionBinding>>,
    successStatus: string
  ) => {
    setActionBindings(nextBindings);
    try {
      const json = serializeMhrActionRegistry(nextBindings, {
        modelFamily,
        identityMin: identityRange.min,
        identityMax: identityRange.max,
        poseLimits
      });
      let localStatus = "LOCAL SAVE FAILED";
      try {
        await saveMhrActionRegistryLocally(storageNamespace, modelFamily, json, window.indexedDB);
        localStatus = "LOCAL SAVED";
      } catch {
        // Cloud persistence remains independent of browser storage availability.
      }
      let cloudStatus = "CLOUD SYNC NOT CONFIGURED";
      if (registrySyncRef.current) {
        try {
          const revision = await registrySyncRef.current.save(modelFamily, json);
          cloudStatus = `CLOUD REVISION ${revision}`;
        } catch {
          cloudStatus = "CLOUD SYNC FAILED";
        }
      }
      setRegistryStorageStatus(`${localStatus} · ${cloudStatus} · ${Object.keys(nextBindings).length} 个动作绑定`);
      setError("");
      setStatus(successStatus);
    } catch (storageError) {
      setRegistryStorageStatus("本地保存失败 · 请导出 JSON 备份");
      setError(storageError instanceof Error ? storageError.message : "本地动作注册表保存失败");
      setStatus(successStatus + " · 当前会话可用，建议立即导出备份");
    }
  };

  const registerCurrentClip = async () => {
    if (safetyState !== "ready" || surfaceRef.current?.state !== "ready" || !modelFamily || poseLimits.length !== 204 || motionFrames.length < 2 ||
        !bindingReviewer.trim() || !bindingNotes.trim() || playbackState === "playing") {
      setError("需要有效动作片段、完整 MHR 元数据、审核者及语义审核说明。");
      return;
    }
    const clip = { version: 1 as const, durationMs: motionDurationMs, keyframes: motionFrames };
    const binding: MhrActionBinding = {
      action: bindingAction,
      clipId: `capture-${bindingAction.toLowerCase()}-${Date.now()}`,
      modelFamily,
      source: "runtime-capture",
      loop: bindingLoop,
      returnToIdle: false,
      semanticReview: {
        status: "human-reviewed",
        reviewer: bindingReviewer.trim(),
        reviewedAt: new Date().toISOString(),
        notes: bindingNotes.trim()
      },
      clip
    };
    const result = resolveMhrActionBinding(bindingAction, { ...actionBindings, [bindingAction]: binding }, {
      modelFamily,
      identityMin: identityRange.min,
      identityMax: identityRange.max,
      poseLimits
    });
    if (!result.available) {
      setError(result.detail);
      return;
    }
    await persistActionBindings(
      { ...actionBindings, [bindingAction]: binding },
      `已登记动作片段 · ${MHR_ACTION_LABELS[bindingAction] ?? bindingAction}`
    );
  };

  const addSemanticCalibrationFeature = () => {
    try {
      if (!calibrationFeatureId.trim() || !calibrationJointName || !calibrationReferenceJointName ||
          calibrationJointName === calibrationReferenceJointName ||
          !calibrationExpectedMin.trim() || !calibrationExpectedMax.trim()) {
        throw new Error("请填写唯一特征 ID、两个不同的真实 Rig 关节和人工审核的范围。");
      }
      const expectedMin = Number(calibrationExpectedMin);
      const expectedMax = Number(calibrationExpectedMax);
      if (!Number.isFinite(expectedMin) || !Number.isFinite(expectedMax) || expectedMin > expectedMax) {
        throw new Error("校准范围必须是有限数字，且最小值不能大于最大值。");
      }
      const current = bindingSemanticFeaturesJson.trim() ? JSON.parse(bindingSemanticFeaturesJson) : [];
      if (!Array.isArray(current) || current.length >= 32) throw new Error("特征 JSON 必须是数组，且最多包含 32 项。");
      if (current.some((feature) => feature && feature.id === calibrationFeatureId.trim())) {
        throw new Error("特征 ID 必须唯一。");
      }
      const feature = {
        id: calibrationFeatureId.trim(),
        kind: calibrationFeatureKind,
        joint: calibrationJointName,
        referenceJoint: calibrationReferenceJointName,
        axis: calibrationFeatureAxis,
        expectedMin,
        expectedMax
      };
      setBindingSemanticFeaturesJson(JSON.stringify([...current, feature], null, 2));
      setCalibrationFeatureId("");
      setCalibrationExpectedMin("");
      setCalibrationExpectedMax("");
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "校准特征添加失败");
    }
  };

  const saveSemanticCalibrationProfile = async () => {
    const binding = actionBindings[bindingAction];
    if (!binding || !activeExecution || activeExecution.status !== "completed" ||
        activeExecution.action !== bindingAction || activeExecution.clipId !== binding.clipId ||
        !modelFamily || playbackState === "playing" || !bindingReviewer.trim() || !bindingNotes.trim()) {
      setError("必须先登记并完整播放当前动作绑定，确认真实 Runtime 参考样本后才能创建语义校准包。");
      return;
    }
    try {
      const features = JSON.parse(bindingSemanticFeaturesJson);
      const calibration = createMhrActionSemanticProfileFromReference({
        action: bindingAction,
        modelFamily,
        referenceClipId: binding.clipId,
        reviewer: bindingReviewer.trim(),
        notes: bindingNotes.trim(),
        features
      }, actionSkeletonSamplesRef.current, {
        samplesDecimated: actionSkeletonSamplesDecimatedRef.current
      });
      const nextBinding = { ...binding, semanticProfile: calibration.profile };
      const resolved = resolveMhrActionBinding(bindingAction, { ...actionBindings, [bindingAction]: nextBinding }, {
        modelFamily,
        identityMin: identityRange.min,
        identityMax: identityRange.max,
        poseLimits
      });
      if (!resolved.available) throw new Error(resolved.detail);
      const nextBindings = { ...actionBindings, [bindingAction]: nextBinding };
      await persistActionBindings(
        nextBindings,
        `已保存人工参考动作语义校准包 · ${MHR_ACTION_LABELS[bindingAction] ?? bindingAction}`
      );
      const updatedExecution = { ...activeExecution, semanticValidation: calibration.validation };
      setActiveExecution(updatedExecution);
      onActionExecution?.(updatedExecution);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "语义校准包创建失败");
    }
  };

  const runPoseSensitivity = async () => {
    const parameter = poseParameters[selectedPoseIndex];
    if (!parameter || !parameter.bounded || parameter.min === null || parameter.max === null ||
        runningPoseSensitivity || safetyState !== "ready" || !surfaceReady) return;
    const currentValue = poseCoefficients[selectedPoseIndex] ?? 0;
    const span = parameter.max - parameter.min;
    const magnitude = Math.min(0.1, span * 0.05);
    let delta = currentValue + magnitude <= parameter.max ? magnitude : -magnitude;
    if (currentValue + delta < parameter.min || currentValue + delta > parameter.max || Math.abs(delta) < 1e-8) {
      setError("当前参数值附近没有足够的资产许可扰动范围，无法执行敏感度实验。");
      return;
    }
    setRunningPoseSensitivity(true);
    setPoseSensitivityResult(null);
    try {
      const result = await new MhrPoseSensitivityClient({
        endpoint: `${MHR_API_BASE}/api/v1/pose-sensitivity`
      }).run({
        identity_coeffs: [...identityCoefficients],
        model_parameters: [...poseCoefficients],
        face_expr_coeffs: [...expressionCoefficients]
      }, selectedPoseIndex, delta);
      setPoseSensitivityResult(result);
      setStatus(`姿态参数敏感度实验完成 · ${parameter.name}`);
      setError("");
    } catch (cause) {
      const detail = cause instanceof Error ? cause.message : "姿态参数敏感度实验失败";
      setError(detail);
      setStatus("姿态参数敏感度实验失败");
    } finally {
      setRunningPoseSensitivity(false);
    }
  };

  const motionAnalysis = useMemo(() => {
    if (motionFrames.length < 2) return null;
    try {
      return analyzeMhrMotionClip({
        version: 1,
        durationMs: motionDurationMs,
        keyframes: motionFrames
      }, {
        identityMin: identityRange.min,
        identityMax: identityRange.max,
        poseLimits
      });
    } catch {
      return null;
    }
  }, [motionFrames, motionDurationMs, identityRange.min, identityRange.max, poseLimits]);

  const rigMotionProjection = useMemo(() => {
    if (motionFrames.length < 2 || poseParameters.length !== 204 || jointInspection.length !== 127) return null;
    try {
      return analyzeMhrMotionRigProjection({
        clip: { version: 1, durationMs: motionDurationMs, keyframes: motionFrames },
        parameters: poseParameters,
        joints: jointInspection.map((joint) => ({ index: joint.index, name: joint.name }))
      });
    } catch {
      return null;
    }
  }, [motionFrames, motionDurationMs, poseParameters, jointInspection]);

  const selectedPoseParameter = poseParameters[selectedPoseIndex];
  const poseCoordinateAudit = poseParameters.length === 204
    ? auditMhrPoseRotationCoordinates(poseParameters)
    : [];
  const selectedPoseCoordinateAudit = poseCoordinateAudit[selectedPoseIndex] ?? null;

  return (
    <div className="human-viewport">
      <div className="human-canvas" ref={hostRef} />
      {surfaceReady && surfaceBoundsAudit && <div className="mhr-skeleton-bounds-audit" role="status" aria-live="polite">空间范围粗检（非贴合评分）：{surfaceBoundsAudit.withinExpandedBoundsCount}/{surfaceBoundsAudit.jointCount} · { (surfaceBoundsAudit.coverageRatio * 100).toFixed(1) }% · 容差 ±{(surfaceBoundsAudit.toleranceMeters * 1000).toFixed(0)} mm · 超容差最大距离 { (surfaceBoundsAudit.maxOutsideDistanceMeters * 1000).toFixed(0) } mm</div>}
      {surfaceReady && <button className="mhr-skeleton-toggle" aria-pressed={showSkeletonOverlay} onClick={() => setShowSkeletonOverlay((current) => {
        const next = !current;
        showSkeletonOverlayRef.current = next;
        if (skeletonOverlayRef.current) skeletonOverlayRef.current.group.visible = next;
        return next;
      })}>{showSkeletonOverlay ? "隐藏骨架线框" : "显示骨架线框"}</button>}
      <div className="model-overlay">
        <span className={status.includes("已就绪") ? "model-indicator ready" : "model-indicator"} />
        {status}
      </div>
      {error && <div className="model-hint">MHR: {error}. 请检查 MHR 服务健康状态，并安装已获许可的 LOD 1 运行资产。<button className="mhr-retry" onClick={() => { setError(""); setVertexCount(0); setSurfaceReady(false); setStatus("正在重新连接 MHR 运行服务"); setRetryRevision((value) => value + 1); }}>重试连接</button></div>}
      {surfaceReady && <div className="mhr-motion-keyframe" style={{ position: "absolute", left: 12, bottom: 44, maxWidth: 360, zIndex: 4 }}>
        <label style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <input
            type="checkbox"
            checked={requireMeshEvidence}
            onChange={(event) => setRequireMeshEvidence(event.target.checked)}
          />
          网格证据缺失时拒绝提交
        </label>
        <small>顶点位移只证明网格发生可测量变化，不代表解剖形状、肌肉变形或医学验证通过。</small>
        {simulationQuality && <>
          <strong>最近一次模拟姿态事务：{simulationQuality.transactionStatus}</strong>
          <small>参数拟合：{simulationQuality.parameterFitStatus} · 骨架回读：{simulationQuality.readbackStatus}</small>
          <small>网格证据：{simulationQuality.meshStatus}{simulationQuality.displacementRmsM !== null ? ` · RMS ${(simulationQuality.displacementRmsM * 1000).toFixed(3)} mm / 最大 ${((simulationQuality.displacementMaxM ?? 0) * 1000).toFixed(3)} mm` : " · 未测量"}</small>
          <small>未进行医学或生物力学标定；127 关节回读通过不等于完整人体网格变形通过。</small>
          {simulationQuality.staleOrCancelled && <small role="status">请求已取消或被新请求取代，迟到结果不得提交。</small>}
          {simulationQuality.rejectionReasons.length > 0 && <small role="alert">拒绝原因：{simulationQuality.rejectionReasons.join("、")}</small>}
        </>}
      </div>}
      {surfaceReady && expressions.length === 72 && <div className="mhr-controls">
        <section className="mhr-pose-control mhr-identity-control">
          <label htmlFor="mhr-identity">身份 / 体型系数</label>
          <select id="mhr-identity" value={selectedIdentityIndex} onChange={(event) => {
            const index = Number(event.target.value);
            setSelectedIdentityIndex(index);
            setIdentityValue(identityCoefficients[index] ?? 0);
          }} disabled={safetyState !== "ready" || applyingIdentity || applyingExpression || applyingPose}>
            {Array.from({ length: 45 }, (_, index) => <option key={index} value={index}>身份系数 {String(index + 1).padStart(2, "0")}</option>)}
          </select>
          <input aria-label="MHR 身份/体型系数数值" type="range" min={identityRange.min} max={identityRange.max} step="0.01" value={identityValue} onChange={(event) => setIdentityValue(Number(event.target.value))} disabled={safetyState !== "ready" || applyingIdentity || applyingExpression || applyingPose}/>
          <output>{identityValue.toFixed(2)} · [{identityRange.min.toFixed(1)}, {identityRange.max.toFixed(1)}]</output>
          <small>潜在体型系数；不是具体的解剖测量值。</small>
          <button className="mhr-retry" onClick={() => void applyIdentity()} disabled={safetyState !== "ready" || applyingIdentity || applyingExpression || applyingPose}>{applyingIdentity ? "正在计算..." : "应用身份/体型参数"}</button>
        </section>
        {poseParameters.length === 204 && selectedPoseParameter && <section className="mhr-pose-control">
          <label htmlFor="mhr-pose">身体 / 骨架参数</label>
          <select id="mhr-pose" value={selectedPoseIndex} onChange={(event) => {
            const index = Number(event.target.value);
            setSelectedPoseIndex(index);
            setPoseValue(poseCoefficients[index] ?? 0);
          }} disabled={safetyState !== "ready" || applyingPose || applyingExpression || applyingIdentity}>
            {poseParameters.map((parameter) => <option key={parameter.index} value={parameter.index}>{String(parameter.index + 1).padStart(3, "0")} · {parameter.name} · {parameter.category}</option>)}
          </select>
          {selectedPoseParameter.bounded && selectedPoseParameter.min !== null && selectedPoseParameter.max !== null ? <>
            <input aria-label="MHR 姿态参数数值" type="range" min={selectedPoseParameter.min} max={selectedPoseParameter.max} step="0.01" value={poseValue} onChange={(event) => {
              setPoseValue(Number(event.target.value));
            }} disabled={safetyState !== "ready" || applyingPose || applyingExpression || applyingIdentity}/>
            <output>{poseValue.toFixed(3)} · [{selectedPoseParameter.min.toFixed(2)}, {selectedPoseParameter.max.toFixed(2)}]</output>
          </> : <small>MHR 未提供明确最小/最大限制 · 已禁用编辑</small>}
          <small>直接影响关节：{selectedPoseParameter.joints.length ? selectedPoseParameter.joints.join(", ") : "未列出"}</small>
          <small>参数通道贡献：{selectedPoseParameter.joint_influences.flatMap((influence) =>
            influence.channels.map((channel) =>
              `${influence.joint} · ${MHR_TRANSFORM_CHANNEL_LABELS[channel.channel]} ${channel.coefficient >= 0 ? "+" : ""}${channel.coefficient.toFixed(3)}`
            )
          ).join("；") || "未检测到直接变换通道影响"}</small>
          {selectedPoseCoordinateAudit && <small>旋转坐标审计：{selectedPoseCoordinateAudit.classification === "direct_single_joint_rotation_channel" ? `单关节单通道模型坐标候选（${selectedPoseCoordinateAudit.rotation_channel}）` : selectedPoseCoordinateAudit.classification === "coupled_multiple_joints" ? "多关节耦合参数" : selectedPoseCoordinateAudit.classification === "mixed_or_multiple_transform_channels" ? "多变换通道混合参数" : selectedPoseCoordinateAudit.classification === "translation_or_scale_only" ? "仅平移或比例参数" : "无直接骨架影响"} · 不可直接作为生物力学执行器</small>}
          <button className="mhr-retry" onClick={() => void applyPoseParameter()} disabled={safetyState !== "ready" || !selectedPoseParameter.bounded || applyingPose || applyingExpression || applyingIdentity || runningPoseSensitivity}>{applyingPose ? "正在计算..." : "应用姿态参数"}</button>
          <button className="mhr-retry" onClick={() => void runPoseSensitivity()} disabled={safetyState !== "ready" || !selectedPoseParameter.bounded || applyingPose || applyingExpression || applyingIdentity || runningPoseSensitivity}>{runningPoseSensitivity ? "正在进行双次推理实验..." : "测量该参数的模型影响"}</button>
          {poseSensitivityResult && poseSensitivityResult.parameter.index === selectedPoseIndex && <div className="mhr-motion-keyframe" role="status" aria-live="polite">
            <strong>单参数有限差分结果 · {poseSensitivityResult.parameter.name}</strong>
            <small>扰动：{poseSensitivityResult.parameter.delta >= 0 ? "+" : ""}{poseSensitivityResult.parameter.delta.toFixed(4)} · 变化关节：{poseSensitivityResult.response.changed_joint_count}/{rigJointCount}</small>
            <small>网格顶点：{poseSensitivityResult.response.vertex_count.toLocaleString()} · 位移 RMS：{(poseSensitivityResult.response.vertex_displacement_rms_m * 1000).toFixed(3)} mm</small>
            <small>最大顶点位移：{(poseSensitivityResult.response.vertex_displacement_max_m * 1000).toFixed(3)} mm</small>
            {poseSensitivityResult.response.joint_deltas.slice(0, 5).map((joint) => <small key={joint.joint_index}>{joint.joint_name} · 平移 {Math.hypot(...joint.translation_delta_m).toFixed(4)} m · 旋转 {joint.rotation_delta_degrees.toFixed(3)}° · 缩放 {joint.scale_delta.toFixed(5)}</small>)}
            {poseSensitivityResult.response.joint_deltas.length > 5 && <small>另有 {poseSensitivityResult.response.joint_deltas.length - 5} 个变化关节未展开。</small>}
            <small>此结果仅表示模型输出对参数的响应，不是医学解剖、关节活动度或生物力学验证。</small>
          </div>}
        </section>}

        {jointInspection.length === 127 && <section className="mhr-motion-control mhr-joint-inspector">
          <label htmlFor="mhr-joint-inspector">骨架关节检查器</label>
          <small>按 MHR 原始 rig 索引检查父子层级和模型参数影响。关节名称沿用上游标识，不自动赋予医学解剖含义。</small>
          <select id="mhr-joint-inspector" value={selectedJointIndex} onChange={(event) => setSelectedJointIndex(Number(event.target.value))}>
            {jointInspection.map((joint) => <option key={joint.index} value={joint.index}>
              {String(joint.index).padStart(3, "0")} · {joint.name} · 深度 {joint.depth}
            </option>)}
          </select>
          {selectedJointInspection && <>
            <small>父关节：{selectedJointInspection.parent ?? "根节点"}</small>
            <small>直接子节点：{selectedJointInspection.children.join("、") || "无"}</small>
            <small>祖先路径：{selectedJointInspection.ancestors.join(" → ") || "根节点"}</small>
            <small>后代数量：{selectedJointInspection.descendants.length} · 子树节点：{selectedJointInspection.subtree_joint_count}</small>
            <small>直接受影响的姿态参数：{selectedJointInspection.pose_parameter_influences.length}</small>
            {selectedJointInspection.pose_parameter_influences.slice(0, 12).map((influence) => <div className="mhr-motion-keyframe" key={influence.parameter_index}>
              <span>{String(influence.parameter_index + 1).padStart(3, "0")} · {influence.parameter_name}</span>
              <small>{influence.channels.map((channel) => `${MHR_TRANSFORM_CHANNEL_LABELS[channel.channel]} ${channel.coefficient >= 0 ? "+" : ""}${channel.coefficient.toFixed(3)}`).join(" · ")}</small>
              <button type="button" onClick={() => {
                setSelectedPoseIndex(influence.parameter_index);
                setPoseValue(poseCoefficients[influence.parameter_index] ?? 0);
              }} disabled={poseParameters.length !== 204 || safetyState !== "ready" || applyingPose || applyingExpression || applyingIdentity}>查看参数</button>
            </div>)}
            {selectedJointInspection.pose_parameter_influences.length > 12 && <small>仅显示前 12 项；共 {selectedJointInspection.pose_parameter_influences.length} 项。</small>}
          </>}
        </section>}

        {poseParameters.length === 204 && <section className="mhr-motion-control">
          <label>动作绑定注册表</label>
          <small>可登记采集的动作片段或导入版本化注册表。必须经过人工语义审核；此记录是整理者的声明，并非动作含义的自动验证。</small>
          <select aria-label="动作名称" value={bindingAction} onChange={(event) => setBindingAction(event.target.value as MhrClipAction)}>
            {MHR_CLIP_ACTIONS.map((action) => <option key={action} value={action}>{MHR_ACTION_LABELS[action] ?? action}</option>)}
          </select>
          <input aria-label="语义审核者" placeholder="审核者标识" value={bindingReviewer} onChange={(event) => setBindingReviewer(event.target.value)} />
          <input aria-label="语义审核说明" placeholder="说明该片段为何符合所选动作名称" value={bindingNotes} onChange={(event) => setBindingNotes(event.target.value)} />
          <small>播放模式：单次播放。重复调度功能完成前不启用循环。</small>
          <button className="mhr-retry" onClick={registerCurrentClip} disabled={safetyState !== "ready" || !surfaceReady || motionFrames.length < 2 || playbackState === "playing" || motionInferenceBusy}>登记已审核动作片段</button>
          {calibrationJointNames.length > 0 && activeExecution?.action === bindingAction &&
            activeExecution.clipId === actionBindings[bindingAction]?.clipId && <div className="mhr-motion-analysis">
              <small>参考播放 Rig 已读取 {calibrationJointNames.length} 个真实关节名称；以下选择项直接来自当前 Runtime 元数据。</small>
              <input aria-label="校准特征 ID" placeholder="唯一特征 ID" value={calibrationFeatureId} onChange={(event) => setCalibrationFeatureId(event.target.value)} />
              <select aria-label="校准特征类型" value={calibrationFeatureKind} onChange={(event) => setCalibrationFeatureKind(event.target.value as typeof calibrationFeatureKind)}>
                <option value="relative_joint_axis_excursion_m">相对关节轴向活动范围（米）</option>
                <option value="relative_joint_axis_path_length_m">相对关节轴向往返路径长度（米）</option>
              </select>
              <select aria-label="目标关节" value={calibrationJointName} onChange={(event) => setCalibrationJointName(event.target.value)}>
                <option value="">选择目标关节</option>
                {calibrationJointNames.map((name) => <option key={name} value={name}>{name}</option>)}
              </select>
              <select aria-label="参考关节" value={calibrationReferenceJointName} onChange={(event) => setCalibrationReferenceJointName(event.target.value)}>
                <option value="">选择参考关节</option>
                {calibrationJointNames.map((name) => <option key={name} value={name}>{name}</option>)}
              </select>
              <select aria-label="全局坐标轴" value={calibrationFeatureAxis} onChange={(event) => setCalibrationFeatureAxis(event.target.value as "x" | "y" | "z")}>
                <option value="x">X 轴</option><option value="y">Y 轴</option><option value="z">Z 轴</option>
              </select>
              <input aria-label="校准范围最小值（米）" type="number" step="any" placeholder="人工审核最小值（米）" value={calibrationExpectedMin} onChange={(event) => setCalibrationExpectedMin(event.target.value)} />
              <input aria-label="校准范围最大值（米）" type="number" step="any" placeholder="人工审核最大值（米）" value={calibrationExpectedMax} onChange={(event) => setCalibrationExpectedMax(event.target.value)} />
              <button type="button" onClick={addSemanticCalibrationFeature}>添加特征到 JSON</button>
            </div>}
          <label>人工参考动作语义校准特征（JSON）</label>
          <textarea aria-label="人工语义校准特征 JSON" rows={5} value={bindingSemanticFeaturesJson} onChange={(event) => setBindingSemanticFeaturesJson(event.target.value)}
            placeholder={'[{"id":"relative-arm-motion","kind":"relative_joint_axis_excursion_m","joint":"实际 Runtime Rig 关节名","referenceJoint":"实际参考关节名","axis":"x","expectedMin":0,"expectedMax":1}]'} />
          <small>必须先登记并播放当前动作绑定；校准包将绑定到该次真实 Runtime Rig 拓扑和参考片段。关节名必须来自实际 Runtime 元数据，范围必须由人工依据参考动作审核填写，不会自动猜测阈值。长动作若发生样本降采样则禁止创建校准包。</small>
          <button type="button" onClick={saveSemanticCalibrationProfile}
            disabled={safetyState !== "ready" || !surfaceReady || !actionBindings[bindingAction] ||
              activeExecution?.status !== "completed" || activeExecution.action !== bindingAction ||
              activeExecution.clipId !== actionBindings[bindingAction]?.clipId || playbackState === "playing" ||
              motionInferenceBusy || !bindingSemanticFeaturesJson.trim()}>从已播放参考动作创建语义校准包</button>
          <small>{Object.keys(actionBindings).length} 个动作绑定 · {registryStorageStatus} · 浏览器本地存储，按账户隔离</small>
          <div className="mhr-motion-buttons">
            <button type="button" onClick={exportActionRegistry} disabled={safetyState !== "ready" || !modelFamily || Object.keys(actionBindings).length === 0 || playbackState === "playing" || importingMotionClip}>导出注册表</button>
            <button type="button" onClick={() => actionRegistryImportInputRef.current?.click()} disabled={safetyState !== "ready" || !modelFamily || poseLimits.length !== 204 || playbackState === "playing" || motionInferenceBusy || importingMotionClip}>导入注册表</button>
            <input ref={actionRegistryImportInputRef} type="file" accept="application/json,.json" onChange={(event) => void importActionRegistry(event)} hidden />
          </div>
          {activeExecution && <small>请求 {activeExecution.requestId.slice(0, 8)} · {MHR_ACTION_LABELS[activeExecution.action] ?? activeExecution.action} · {MHR_EXECUTION_STATUS_LABELS[activeExecution.status] ?? activeExecution.status} · 版本 {activeExecution.revision}</small>}
          {activeExecution?.status === "completed" && (activeExecution.poseEvidence || activeExecution.motionContinuity || activeExecution.semanticValidation) && <button type="button" onClick={exportActionDiagnosticReport} disabled={!modelFamily}>导出本次动作诊断报告</button>}
          {activeExecution?.semanticValidation && <div className="mhr-motion-analysis" role="status" aria-live="polite">
            <small>动作语义校准：{activeExecution.semanticValidation.status}</small>
            {activeExecution.semanticValidation.featureResults.map((feature) => <small key={feature.id}>
              {feature.id} · 实测 {feature.observed.toFixed(4)} {feature.unit === "radians" ? "弧度" : "米"} · 校准范围 [{feature.expectedMin.toFixed(4)}, {feature.expectedMax.toFixed(4)}] {feature.unit === "radians" ? "弧度" : "米"} · {feature.passed ? "范围内" : "超出范围"}
            </small>)}
            <small>{activeExecution.semanticValidation.detail} 该结果只表示符合人工校准的参考包络，不等同于动作语义正确、自然度或生物力学安全已通过。</small>
          </div>}
          {activeExecution?.motionContinuity && <div className="mhr-motion-analysis" role="status" aria-live="polite">
            <small>真实 MHR 全局骨架轨迹 · {activeExecution.motionContinuity.sampleCount} 个 Runtime 样本 · {activeExecution.motionContinuity.jointCount} 个关节 · {(activeExecution.motionContinuity.sampledDurationMs / 1000).toFixed(2)} 秒</small>
            <small>采样间隔：最短 {activeExecution.motionContinuity.samplingQuality.minIntervalMs.toFixed(1)} ms · 中位 {activeExecution.motionContinuity.samplingQuality.medianIntervalMs.toFixed(1)} ms · 最大 {activeExecution.motionContinuity.samplingQuality.maxIntervalMs.toFixed(1)} ms（{activeExecution.motionContinuity.samplingQuality.maxGapStartMs.toFixed(1)}–{activeExecution.motionContinuity.samplingQuality.maxGapEndMs.toFixed(1)} ms）</small>
            <small>根节点坐标系：{activeExecution.motionContinuity.perJoint[activeExecution.motionContinuity.rootJointIndex]?.jointName ?? "未知"}；以下根相对指标已扣除根节点平移、旋转和统一缩放。</small>
            <small>最大根相对关节速度：{activeExecution.motionContinuity.peaks.rootRelativeVelocityMPerSecond.available ? activeExecution.motionContinuity.peaks.rootRelativeVelocityMPerSecond.jointName + " · " + activeExecution.motionContinuity.peaks.rootRelativeVelocityMPerSecond.value!.toFixed(4) + " 米/秒" : "样本不足，无法计算"}</small>
            <small>最大根相对关节加速度：{activeExecution.motionContinuity.peaks.rootRelativeAccelerationMPerSecond2.available ? activeExecution.motionContinuity.peaks.rootRelativeAccelerationMPerSecond2.jointName + " · " + activeExecution.motionContinuity.peaks.rootRelativeAccelerationMPerSecond2.value!.toFixed(4) + " 米/秒²" : "样本不足，无法计算"}</small>
            <small>最大根相对关节 jerk：{activeExecution.motionContinuity.peaks.rootRelativeJerkMPerSecond3.available ? activeExecution.motionContinuity.peaks.rootRelativeJerkMPerSecond3.jointName + " · " + activeExecution.motionContinuity.peaks.rootRelativeJerkMPerSecond3.value!.toFixed(4) + " 米/秒³" : "样本不足，无法计算"}</small>
            <small>最大根相对关节角速度：{activeExecution.motionContinuity.peaks.rootRelativeAngularVelocityRadPerSecond.available ? activeExecution.motionContinuity.peaks.rootRelativeAngularVelocityRadPerSecond.jointName + " · " + activeExecution.motionContinuity.peaks.rootRelativeAngularVelocityRadPerSecond.value!.toFixed(4) + " 弧度/秒" : "样本不足，无法计算"}</small>
            <small>最大根相对关节角加速度：{activeExecution.motionContinuity.peaks.rootRelativeAngularAccelerationRadPerSecond2.available ? activeExecution.motionContinuity.peaks.rootRelativeAngularAccelerationRadPerSecond2.jointName + " · " + activeExecution.motionContinuity.peaks.rootRelativeAngularAccelerationRadPerSecond2.value!.toFixed(4) + " 弧度/秒²" : "样本不足，无法计算"}</small>
            <small>最大根相对关节角 jerk：{activeExecution.motionContinuity.peaks.rootRelativeAngularJerkRadPerSecond3.available ? activeExecution.motionContinuity.peaks.rootRelativeAngularJerkRadPerSecond3.jointName + " · " + activeExecution.motionContinuity.peaks.rootRelativeAngularJerkRadPerSecond3.value!.toFixed(4) + " 弧度/秒³" : "样本不足，无法计算"}</small>
            <small>最大关节平移速度:{activeExecution.motionContinuity.peaks.translationVelocityMPerSecond.available ? activeExecution.motionContinuity.peaks.translationVelocityMPerSecond.jointName + " · " + activeExecution.motionContinuity.peaks.translationVelocityMPerSecond.value!.toFixed(4) + " 米/秒 · 峰值时间 " + activeExecution.motionContinuity.peaks.translationVelocityMPerSecond.peakTimeMs!.toFixed(1) + " ms" : "样本不足，无法计算"}</small>
            <small>最大关节平移加速度：{activeExecution.motionContinuity.peaks.translationAccelerationMPerSecond2.available ? activeExecution.motionContinuity.peaks.translationAccelerationMPerSecond2.jointName + " · " + activeExecution.motionContinuity.peaks.translationAccelerationMPerSecond2.value!.toFixed(4) + " 米/秒² · 峰值时间 " + activeExecution.motionContinuity.peaks.translationAccelerationMPerSecond2.peakTimeMs!.toFixed(1) + " ms" : "样本不足，无法计算"}</small>
            <small>最大关节平移 jerk：{activeExecution.motionContinuity.peaks.translationJerkMPerSecond3.available ? activeExecution.motionContinuity.peaks.translationJerkMPerSecond3.jointName + " · " + activeExecution.motionContinuity.peaks.translationJerkMPerSecond3.value!.toFixed(4) + " 米/秒³" : "样本不足，无法计算"}</small>
            <small>最大关节角速度：{activeExecution.motionContinuity.peaks.angularVelocityRadPerSecond.available ? activeExecution.motionContinuity.peaks.angularVelocityRadPerSecond.jointName + " · " + activeExecution.motionContinuity.peaks.angularVelocityRadPerSecond.value!.toFixed(4) + " 弧度/秒" : "样本不足，无法计算"}</small>
            <small>最大关节角加速度：{activeExecution.motionContinuity.peaks.angularAccelerationRadPerSecond2.available ? activeExecution.motionContinuity.peaks.angularAccelerationRadPerSecond2.jointName + " · " + activeExecution.motionContinuity.peaks.angularAccelerationRadPerSecond2.value!.toFixed(4) + " 弧度/秒²" : "样本不足，无法计算"}</small>
            <small>最大关节角 jerk：{activeExecution.motionContinuity.peaks.angularJerkRadPerSecond3.available ? activeExecution.motionContinuity.peaks.angularJerkRadPerSecond3.jointName + " · " + activeExecution.motionContinuity.peaks.angularJerkRadPerSecond3.value!.toFixed(4) + " 弧度/秒³" : "样本不足，无法计算"}</small>
            {activeExecution.motionContinuity.warnings.map((warning) => <small key={warning}>采样提示：{warning}</small>)}
            <small>{activeExecution.motionContinuity.samplesDecimated ? "长动作已启用样本降采样以限制内存；" : ""}仅基于成功返回的真实 Runtime 样本做有限差分；丢弃帧不重建，不代表动作语义、平衡、接触、肌肉力或自然度已通过。</small>
          </div>}
        </section>}
        {poseParameters.length === 204 && <section className="mhr-motion-control">
          <div className="mhr-motion-heading">
            <label>动作时间线</label>
            <output>{(timelinePositionMs / 1000).toFixed(2)} / {(motionDurationMs / 1000).toFixed(2)} 秒</output>
          </div>
          <input aria-label="MHR 动作片段时长" type="range" min="1000" max="600000" step="250" value={motionDurationMs} onChange={(event) => {
            const duration = Number(event.target.value);
            playbackControllerRef.current?.dispose();
            playbackControllerRef.current = null;
            playbackClipRevisionRef.current = -1;
            setMotionClipRevision((revision) => revision + 1);
            setMotionDurationMs(duration);
            setCaptureTimeMs((value) => Math.min(value, duration));
            setMotionFrames((frames) => frames.filter((frame) => frame.timeMs <= duration));
            setSelectedMotionKeyframeTime((time) => Math.min(time, duration));
          }} disabled={playbackState === "playing" || motionInferenceBusy || importingMotionClip}/>
          <div className="mhr-motion-progress"><span style={{ width: `${Math.min(100, (timelinePositionMs / motionDurationMs) * 100)}%` }}/></div>
          <label className="mhr-motion-time-label">采集时间 {(captureTimeMs / 1000).toFixed(2)} 秒</label>
          <input aria-label="MHR 关键帧采集时间" type="range" min="0" max={motionDurationMs} step="50" value={captureTimeMs} onChange={(event) => setCaptureTimeMs(Number(event.target.value))} disabled={playbackState === "playing" || motionInferenceBusy || importingMotionClip}/>
          <small>{motionFrames.length} 个关键帧 · {poseLimits.filter((limit) => limit.bounded).length}/204 项姿态参数范围已校验</small>
          <div className="mhr-motion-keyframes" aria-label="动作关键帧列表">
            {motionFrames.map((frame) => <div className={selectedMotionKeyframeTime === frame.timeMs ? "mhr-motion-keyframe selected" : "mhr-motion-keyframe"} key={frame.timeMs}>
              <button type="button" onClick={() => selectMotionKeyframe(frame)} disabled={playbackState === "playing" || motionInferenceBusy || importingMotionClip}>
                {(frame.timeMs / 1000).toFixed(2)} 秒
              </button>
              <small>{frame.timeMs === 0 ? "起始" : "关键帧"}</small>
            </div>)}
          </div>
          <div className="mhr-motion-buttons">
            <button type="button" onClick={deleteSelectedMotionKeyframe} disabled={selectedMotionKeyframeTime === 0 || playbackState === "playing" || motionInferenceBusy || importingMotionClip}>删除选中帧</button>
            <button type="button" onClick={exportMotionClip} disabled={motionFrames.length < 2 || !modelFamily || playbackState === "playing" || motionInferenceBusy || importingMotionClip}>导出 JSON</button>
            <button type="button" onClick={() => motionImportInputRef.current?.click()} disabled={!modelFamily || poseLimits.length !== 204 || poseParameters.length !== 204 || expressions.length !== 72 || playbackState === "playing" || motionInferenceBusy || importingMotionClip}>导入 JSON</button>
            <input ref={motionImportInputRef} type="file" accept="application/json,.json" onChange={(event) => void importMotionClip(event)} hidden />
          </div>
          <button className="mhr-retry" onClick={captureMotionKeyframe} disabled={playbackState === "playing" || motionInferenceBusy || importingMotionClip || applyingIdentity || applyingPose || applyingExpression}>采集关键帧</button>
          <div className="mhr-motion-buttons">
            <button onClick={playMotion} disabled={safetyState !== "ready" || playbackState === "playing" || motionInferenceBusy || importingMotionClip || motionFrames.length < 2}>播放</button>
            <button onClick={pauseMotion} disabled={playbackState !== "playing"}>暂停</button>
            <button onClick={stopMotion} disabled={playbackState === "stopped" && !motionInferenceBusy}>停止</button>
          </div>
          {motionAnalysis && <div className="mhr-motion-analysis" role="status" aria-live="polite">
            <small>关键帧系数轨迹诊断 · {motionAnalysis.intervalCount} 个时间区间 · 非动作质量评分</small>
            <small>姿态参数：RMS 变化 {motionAnalysis.pose.rmsDelta.toFixed(4)} · 峰值速度 {motionAnalysis.pose.maxAbsVelocityPerSecond.toFixed(4)}/秒{motionAnalysis.pose.peakParameterIndex === null ? "" : ` · 参数 #${motionAnalysis.pose.peakParameterIndex + 1}`}</small>
            <small>面部表情：RMS 变化 {motionAnalysis.faceExpression.rmsDelta.toFixed(4)} · 峰值速度 {motionAnalysis.faceExpression.maxAbsVelocityPerSecond.toFixed(4)}/秒</small>
            <small>身份系数最大变化 {motionAnalysis.identity.maxAbsDelta.toFixed(4)} · 采样覆盖 {(motionAnalysis.sampledDurationMs / 1000).toFixed(2)} 秒</small>
            {rigMotionProjection && <>
              <small>资产线性映射到 Rig 局部通道的估计 · 影响关节 {rigMotionProjection.affectedJointCount}/127 · 变化通道 {rigMotionProjection.affectedChannelCount} · 未经真实 Deform 回读验证</small>
              {rigMotionProjection.topChannels.slice(0, 5).map((channel) => <small key={`${channel.jointIndex}:${channel.channel}`}>
                {channel.jointName} · {channel.channel} · 峰值变化 {channel.maxAbsDelta.toFixed(5)} · 峰值速度 {channel.maxAbsVelocityPerSecond.toFixed(5)} {channel.unit === "meters" ? "米/秒" : channel.unit === "radians" ? "弧度/秒" : "log2 比例/秒"}
              </small>)}
              <small>该结果由资产提供的线性参数影响矩阵投影得到，描述 Rig 局部变换通道估计，不是模型实际全局骨架轨迹、关节角度或动作质量评分。</small>
            </>}
            <small>这些数值只描述 MHR 系数空间的变化速度；没有标定参数到关节运动的关系前，不用于判断动作自然度或生物力学安全性。</small>
          </div>}
          <small>仅播放已采集且通过元数据校验的关键帧。未定义范围的姿态参数保持为零。</small>
        </section>}
        <section className="mhr-expression-control">
          <label htmlFor="mhr-expression">面部表情</label>
          <select id="mhr-expression" value={selectedExpression} onChange={(event) => {
            const index = expressions.indexOf(event.target.value);
            setSelectedExpression(event.target.value);
            setExpressionValue(expressionCoefficients[index] ?? 0);
          }} disabled={safetyState !== "ready" || applyingExpression || applyingPose || applyingIdentity}>{expressions.map((name) => <option key={name} value={name}>{name}</option>)}</select>
          <input aria-label="MHR 面部表情系数" type="range" min="-1" max="1" step="0.01" value={expressionValue} onChange={(event) => setExpressionValue(Number(event.target.value))} disabled={safetyState !== "ready" || applyingExpression || applyingPose || applyingIdentity}/>
          <output>{expressionValue.toFixed(2)}</output>
          <button className="mhr-retry" onClick={() => void applyExpression()} disabled={safetyState !== "ready" || applyingExpression || applyingPose || applyingIdentity}>{applyingExpression ? "正在计算..." : "应用表情"}</button>
        </section>
      </div>}
      <div className="animation-overlay">{vertexCount ? `${vertexCount.toLocaleString()} 个顶点 · ${rigJointCount} 个已校验 rig 关节 · MHR 原生拓扑` : "等待 MHR 原生网格"}</div>
      <div className="viewport-help">拖动旋转视角 · 滚动缩放</div>
    </div>
  );
}
