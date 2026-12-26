/// <reference types="vite/client" />
import { useEffect, useRef, useState, type ChangeEvent } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { MhrDeformClient } from "./mhr-deform-client";
import { MhrNativeSurfaceController } from "./mhr-native-surface";
import { MhrTopologyClient } from "./mhr-topology";
import type { MhrGlobalSkeleton } from "./mhr-skeleton-transforms";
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

export type MhrViewportActionRequest = { requestId: string; action: string } | null;
export type MhrNativeViewportProps = {
  actionRequest?: MhrViewportActionRequest;
  onActionExecution?: (execution: MhrActionExecution) => void;
  storageNamespace?: string;
  registrySync?: {
    load: (modelFamily: string) => Promise<{ document: string; revision: number } | null>;
    save: (modelFamily: string, document: string) => Promise<number>;
  };
  skeletonSyncKey?: string | null;
  onSkeletonFrame?: (skeleton: MhrGlobalSkeleton) => void;
};

export default function MhrNativeViewport({
  actionRequest = null,
  onActionExecution,
  storageNamespace = "local",
  registrySync,
  skeletonSyncKey = null,
  onSkeletonFrame
}: MhrNativeViewportProps) {
  const hostRef = useRef<HTMLDivElement>(null);
  const latestSkeletonRef = useRef<MhrGlobalSkeleton | null>(null);
  const skeletonFrameCallbackRef = useRef(onSkeletonFrame);
  skeletonFrameCallbackRef.current = onSkeletonFrame;
  const publishSkeletonFrame = (skeleton: MhrGlobalSkeleton) => {
    latestSkeletonRef.current = skeleton;
    skeletonFrameCallbackRef.current?.(skeleton);
  };
  useEffect(() => {
    if (skeletonSyncKey && latestSkeletonRef.current) {
      skeletonFrameCallbackRef.current?.(latestSkeletonRef.current);
    }
  }, [skeletonSyncKey]);
  const [status, setStatus] = useState("CONNECTING TO MHR RUNTIME");
  const [error, setError] = useState("");
  const [vertexCount, setVertexCount] = useState(0);
  const [retryRevision, setRetryRevision] = useState(0);
  const [expressions, setExpressions] = useState<string[]>([]);
  const [modelFamily, setModelFamily] = useState("");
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
  const [surfaceReady, setSurfaceReady] = useState(false);
  const [safetyState, setSafetyState] = useState<"ready" | "paused" | "stopped">("ready");
  const [applyingExpression, setApplyingExpression] = useState(false);
  const [applyingPose, setApplyingPose] = useState(false);
  const [applyingIdentity, setApplyingIdentity] = useState(false);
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
  const [bindingLoop] = useState<"once">("once");
  const [activeExecution, setActiveExecution] = useState<MhrActionExecution | null>(null);
  const handledRequestRef = useRef<string | null>(null);
  const playbackClipRevisionRef = useRef(-1);
  const finalPoseEvidenceRef = useRef<ReturnType<typeof createMhrActionPoseEvidence> | null>(null);
  const playbackControllerRef = useRef<MhrMotionPlaybackController | null>(null);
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
    setSafetyState("ready");
    setExpressions([]);
    setModelFamily("");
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
        await surface.initialize({ signal: abort.signal });
        const [metadataResponse, response] = await Promise.all([
          fetch(`${MHR_API_BASE}/api/v1/metadata`, { signal: abort.signal, headers: { Accept: "application/json" } }),
          surface.deform(NEUTRAL_REQUEST, { signal: abort.signal })
        ]);
        if (!metadataResponse.ok) throw new Error(`MHR metadata request failed with HTTP ${metadataResponse.status}`);
        const metadata = await metadataResponse.json() as {
          model_family?: unknown;
          face_expression_names?: unknown;
          identity_coefficient_count?: unknown;
          identity_coefficient_range?: unknown;
          pose_metadata_available?: unknown;
          pose_parameters?: unknown;
        };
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
        if (typeof metadata.model_family !== "string" || !metadata.model_family.trim()) {
          throw new Error("MHR runtime returned invalid model family metadata");
        }
        setModelFamily(metadata.model_family);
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
              if (!disposed) setRegistryStorageStatus("CLOUD REGISTRY UNAVAILABLE · TRYING LOCAL COPY");
            }
            if (!restoredDocument) {
              restoredDocument = await loadMhrActionRegistryLocally(storageNamespace, metadata.model_family, window.indexedDB);
            }
            if (restoredDocument) {
              const restored = parseMhrActionRegistry(restoredDocument, validationMetadata);
              if (!disposed) {
                setActionBindings(restored);
                setRegistryStorageStatus(`${restoredRevision === null ? "LOCAL" : "CLOUD"} REGISTRY RESTORED · ${Object.keys(restored).length} BINDINGS`);
              }
              let localRestoreStatus = "LOCAL COPY SAVED";
              try {
                await saveMhrActionRegistryLocally(storageNamespace, metadata.model_family, restoredDocument, window.indexedDB);
              } catch {
                localRestoreStatus = "LOCAL COPY UNAVAILABLE";
              }
              if (!disposed && restoredRevision !== null && localRestoreStatus !== "LOCAL COPY SAVED") {
                setRegistryStorageStatus(`CLOUD REGISTRY RESTORED · ${localRestoreStatus}`);
              }
              if (restoredRevision === null && registrySyncRef.current) {
                try {
                  const revision = await registrySyncRef.current.save(
                    metadata.model_family,
                    serializeMhrActionRegistry(restored, validationMetadata)
                  );
                  if (!disposed) setRegistryStorageStatus(`CLOUD REGISTRY SYNCED · REVISION ${revision}`);
                } catch {
                  if (!disposed) setRegistryStorageStatus("LOCAL REGISTRY RESTORED · CLOUD SYNC PENDING");
                }
              }
            } else if (!disposed) {
              setRegistryStorageStatus("NO SAVED ACTION REGISTRY");
            }
          } catch (storageError) {
            if (!disposed) {
              setRegistryStorageStatus("REGISTRY RESTORE FAILED · IMPORT BACKUP JSON");
              setError(storageError instanceof Error ? storageError.message : "Action registry restore failed");
            }
          }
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
        publishSkeletonFrame(response.skeleton);
        setVertexCount(response.vertex_count);
        setSurfaceReady(true);
        setSafetyState("ready");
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
      playbackControllerRef.current?.dispose();
      playbackControllerRef.current = null;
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
        setStatus(`IDENTITY COEFFICIENT · ${selectedIdentityIndex + 1} · ${identityValue.toFixed(2)}`);
      }
    } catch (cause) {
      const detail = cause instanceof Error ? cause.message : "Identity inference failed";
      setError(detail);
      setStatus("IDENTITY UPDATE FAILED");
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
    setStatus(`MOTION KEYFRAME CAPTURED · ${(captureTimeMs / 1000).toFixed(2)} S`);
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
      setError("Capture at least two keyframes and load complete MHR pose metadata before playback");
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
      setError(cause instanceof Error ? cause.message : "Motion clip validation failed");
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
          if (sample.timeMs >= resolution.binding.clip.durationMs) {
            finalPoseEvidenceRef.current = createMhrActionPoseEvidence(
              action, resolution.binding.clipId, sample.model_parameters, result.skeleton, sample.timeMs
            );
          }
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
          setError(cause instanceof Error ? cause.message : "MHR motion playback failed");
          playbackControllerRef.current?.stop();
          setPlaybackState("stopped");
        },
        onComplete: () => {
          setPlaybackState("stopped");
          setStatus("MHR MOTION PLAYBACK COMPLETED · FINAL FRAME APPLIED");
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
    setStatus("MOTION KEYFRAME DELETED");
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
      setStatus("MHR MOTION JSON EXPORTED");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Motion export failed");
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
      setStatus("MHR ACTION REGISTRY EXPORTED");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Action registry export failed");
    }
  };

  const importActionRegistry = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file || importingMotionClip) return;
    if (file.size > MHR_ACTION_REGISTRY_MAX_BYTES) {
      setError("MHR action registry exceeds the 8 MiB import limit");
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
        setRegistryStorageStatus(`${localStatus} · ${cloudStatus} · ${Object.keys(bindings).length} BINDINGS`);
      } catch (storageError) {
        setRegistryStorageStatus("LOCAL SAVE FAILED · EXPORT BACKUP JSON");
        persistenceError = storageError instanceof Error ? storageError.message : "Local action registry save failed";
      }
      setError(persistenceError ?? "");
      setStatus(persistenceError
        ? `REGISTRY IMPORTED · SAVE FAILED · ${Object.keys(bindings).length} BINDINGS`
        : `MHR ACTION REGISTRY IMPORTED · ${Object.keys(bindings).length} BINDINGS`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Action registry import failed");
    } finally {
      setImportingMotionClip(false);
    }
  };

  const importMotionClip = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file || importingMotionClip) return;
    if (file.size > MHR_MOTION_DOCUMENT_MAX_BYTES) {
      setError("MHR motion JSON exceeds the 8 MiB import limit");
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
      setStatus(`MHR MOTION JSON IMPORTED · ${clip.keyframes.length} KEYFRAMES`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Motion import failed");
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
      setStatus("MHR SURFACE PAUSED · ALL DEFORMATION INPUTS BLOCKED");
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
      setStatus("MHR SURFACE RESUMED · DEFORMATION INPUTS ENABLED");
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
      setStatus("EMERGENCY STOP · MHR DEFORMATION LOCKED");
      return;
    }
    if (actionRequest.action === "RESET") {
      playbackControllerRef.current?.stop();
      surfaceRef.current?.reset();
      setSafetyState("ready");
      setTimelinePositionMs(0);
      setPlaybackState("stopped");
      setStatus("MHR SURFACE RESET · MANUAL CONTROL RESTORED");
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
          const detail = cause instanceof Error ? cause.message : "MHR action playback failed";
          setError(detail);
          publish(transitionMhrActionExecution(running, "failed", detail));
        },
        onComplete: () => {
          setPlaybackState("stopped");
          const evidence = finalPoseEvidenceRef.current;
          const detail = evidence
            ? describeMhrActionPoseEvidence(evidence)
            : "Animation completed, but no final skeleton evidence was captured; pose verification is unverified.";
          setStatus(`ACTION ${action} ANIMATION COMPLETED · POSE UNVERIFIED`);
          publish({ ...transitionMhrActionExecution(running, "completed", detail), ...(evidence ? { poseEvidence: evidence } : {}) });
        }
      }
    );
    playbackControllerRef.current = controller;
    controller.play();
  }, [actionRequest, actionBindings, modelFamily, identityRange, poseLimits, surfaceReady, safetyState, motionInferenceBusy, activeExecution, onActionExecution]);

  const registerCurrentClip = async () => {
    if (safetyState !== "ready" || surfaceRef.current?.state !== "ready" || !modelFamily || poseLimits.length !== 204 || motionFrames.length < 2 ||
        !bindingReviewer.trim() || !bindingNotes.trim() || playbackState === "playing") {
      setError("A valid clip, complete MHR metadata, reviewer and semantic review notes are required.");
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
    const nextBindings = { ...actionBindings, [bindingAction]: binding };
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
      setRegistryStorageStatus(`${localStatus} · ${cloudStatus} · ${Object.keys(nextBindings).length} BINDINGS`);
      setError("");
      setStatus(`ACTION CLIP REGISTERED · ${bindingAction}`);
    } catch (storageError) {
      setRegistryStorageStatus("LOCAL SAVE FAILED · EXPORT BACKUP JSON");
      setError(storageError instanceof Error ? storageError.message : "Local action registry save failed");
      setStatus(`ACTION CLIP REGISTERED IN SESSION · ${bindingAction}`);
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
        <section className="mhr-pose-control mhr-identity-control">
          <label htmlFor="mhr-identity">IDENTITY / BODY SHAPE COEFFICIENT</label>
          <select id="mhr-identity" value={selectedIdentityIndex} onChange={(event) => {
            const index = Number(event.target.value);
            setSelectedIdentityIndex(index);
            setIdentityValue(identityCoefficients[index] ?? 0);
          }} disabled={safetyState !== "ready" || applyingIdentity || applyingExpression || applyingPose}>
            {Array.from({ length: 45 }, (_, index) => <option key={index} value={index}>IDENTITY {String(index + 1).padStart(2, "0")}</option>)}
          </select>
          <input aria-label="MHR identity coefficient value" type="range" min={identityRange.min} max={identityRange.max} step="0.01" value={identityValue} onChange={(event) => setIdentityValue(Number(event.target.value))} disabled={safetyState !== "ready" || applyingIdentity || applyingExpression || applyingPose}/>
          <output>{identityValue.toFixed(2)} · [{identityRange.min.toFixed(1)}, {identityRange.max.toFixed(1)}]</output>
          <small>Latent body-shape coefficient; not a named anatomical measurement.</small>
          <button className="mhr-retry" onClick={() => void applyIdentity()} disabled={safetyState !== "ready" || applyingIdentity || applyingExpression || applyingPose}>{applyingIdentity ? "EVALUATING..." : "APPLY IDENTITY"}</button>
        </section>
        {poseParameters.length === 204 && selectedPoseParameter && <section className="mhr-pose-control">
          <label htmlFor="mhr-pose">BODY / RIG PARAMETER</label>
          <select id="mhr-pose" value={selectedPoseIndex} onChange={(event) => {
            const index = Number(event.target.value);
            setSelectedPoseIndex(index);
            setPoseValue(poseCoefficients[index] ?? 0);
          }} disabled={safetyState !== "ready" || applyingPose || applyingExpression || applyingIdentity}>
            {poseParameters.map((parameter) => <option key={parameter.index} value={parameter.index}>{String(parameter.index + 1).padStart(3, "0")} · {parameter.name} · {parameter.category}</option>)}
          </select>
          {selectedPoseParameter.bounded && selectedPoseParameter.min !== null && selectedPoseParameter.max !== null ? <>
            <input aria-label="MHR pose parameter value" type="range" min={selectedPoseParameter.min} max={selectedPoseParameter.max} step="0.01" value={poseValue} onChange={(event) => {
              setPoseValue(Number(event.target.value));
            }} disabled={safetyState !== "ready" || applyingPose || applyingExpression || applyingIdentity}/>
            <output>{poseValue.toFixed(3)} · [{selectedPoseParameter.min.toFixed(2)}, {selectedPoseParameter.max.toFixed(2)}]</output>
          </> : <small>NO EXPLICIT MHR MIN/MAX LIMIT · EDITING DISABLED</small>}
          <small>{selectedPoseParameter.joints.length ? selectedPoseParameter.joints.join(", ") : "No direct joint influence listed"}</small>
          <button className="mhr-retry" onClick={() => void applyPoseParameter()} disabled={safetyState !== "ready" || !selectedPoseParameter.bounded || applyingPose || applyingExpression || applyingIdentity}>{applyingPose ? "EVALUATING..." : "APPLY POSE PARAMETER"}</button>
        </section>}

        {poseParameters.length === 204 && <section className="mhr-motion-control">
          <label>ACTION BINDING REGISTRY</label>
          <small>Register captured clips or import a versioned registry. A human semantic review is required; this record is a curator attestation, not automated proof of action meaning.</small>
          <select aria-label="Action label" value={bindingAction} onChange={(event) => setBindingAction(event.target.value as MhrClipAction)}>
            {MHR_CLIP_ACTIONS.map((action) => <option key={action} value={action}>{action}</option>)}
          </select>
          <input aria-label="Semantic reviewer" placeholder="Reviewer identifier" value={bindingReviewer} onChange={(event) => setBindingReviewer(event.target.value)} />
          <input aria-label="Semantic review notes" placeholder="Describe why this clip matches the action label" value={bindingNotes} onChange={(event) => setBindingNotes(event.target.value)} />
          <small>Playback mode: one-shot. Looping is not enabled until repeat scheduling is implemented.</small>
          <button className="mhr-retry" onClick={registerCurrentClip} disabled={safetyState !== "ready" || !surfaceReady || motionFrames.length < 2 || playbackState === "playing" || motionInferenceBusy}>REGISTER REVIEWED ACTION CLIP</button>
          <small>{Object.keys(actionBindings).length} ACTION BINDINGS · {registryStorageStatus} · BROWSER-LOCAL, ACCOUNT-NAMESPACED</small>
          <div className="mhr-motion-buttons">
            <button type="button" onClick={exportActionRegistry} disabled={safetyState !== "ready" || !modelFamily || Object.keys(actionBindings).length === 0 || playbackState === "playing" || importingMotionClip}>EXPORT REGISTRY</button>
            <button type="button" onClick={() => actionRegistryImportInputRef.current?.click()} disabled={safetyState !== "ready" || !modelFamily || poseLimits.length !== 204 || playbackState === "playing" || motionInferenceBusy || importingMotionClip}>IMPORT REGISTRY</button>
            <input ref={actionRegistryImportInputRef} type="file" accept="application/json,.json" onChange={(event) => void importActionRegistry(event)} hidden />
          </div>
          {activeExecution && <small>REQUEST {activeExecution.requestId.slice(0, 8)} · {activeExecution.action} · {activeExecution.status.toUpperCase()} · REV {activeExecution.revision}</small>}
        </section>}
        {poseParameters.length === 204 && <section className="mhr-motion-control">
          <div className="mhr-motion-heading">
            <label>MOTION TIMELINE</label>
            <output>{(timelinePositionMs / 1000).toFixed(2)} / {(motionDurationMs / 1000).toFixed(2)} S</output>
          </div>
          <input aria-label="MHR motion clip duration" type="range" min="1000" max="600000" step="250" value={motionDurationMs} onChange={(event) => {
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
          <label className="mhr-motion-time-label">CAPTURE AT {(captureTimeMs / 1000).toFixed(2)} S</label>
          <input aria-label="MHR keyframe capture time" type="range" min="0" max={motionDurationMs} step="50" value={captureTimeMs} onChange={(event) => setCaptureTimeMs(Number(event.target.value))} disabled={playbackState === "playing" || motionInferenceBusy || importingMotionClip}/>
          <small>{motionFrames.length} KEYFRAMES · {poseLimits.filter((limit) => limit.bounded).length}/204 POSE RANGES VERIFIED</small>
          <div className="mhr-motion-keyframes" aria-label="Captured motion keyframes">
            {motionFrames.map((frame) => <div className={selectedMotionKeyframeTime === frame.timeMs ? "mhr-motion-keyframe selected" : "mhr-motion-keyframe"} key={frame.timeMs}>
              <button type="button" onClick={() => selectMotionKeyframe(frame)} disabled={playbackState === "playing" || motionInferenceBusy || importingMotionClip}>
                {(frame.timeMs / 1000).toFixed(2)} S
              </button>
              <small>{frame.timeMs === 0 ? "START" : "KEYFRAME"}</small>
            </div>)}
          </div>
          <div className="mhr-motion-buttons">
            <button type="button" onClick={deleteSelectedMotionKeyframe} disabled={selectedMotionKeyframeTime === 0 || playbackState === "playing" || motionInferenceBusy || importingMotionClip}>DELETE SELECTED</button>
            <button type="button" onClick={exportMotionClip} disabled={motionFrames.length < 2 || !modelFamily || playbackState === "playing" || motionInferenceBusy || importingMotionClip}>EXPORT JSON</button>
            <button type="button" onClick={() => motionImportInputRef.current?.click()} disabled={!modelFamily || poseLimits.length !== 204 || poseParameters.length !== 204 || expressions.length !== 72 || playbackState === "playing" || motionInferenceBusy || importingMotionClip}>IMPORT JSON</button>
            <input ref={motionImportInputRef} type="file" accept="application/json,.json" onChange={(event) => void importMotionClip(event)} hidden />
          </div>
          <button className="mhr-retry" onClick={captureMotionKeyframe} disabled={playbackState === "playing" || motionInferenceBusy || importingMotionClip || applyingIdentity || applyingPose || applyingExpression}>CAPTURE KEYFRAME</button>
          <div className="mhr-motion-buttons">
            <button onClick={playMotion} disabled={safetyState !== "ready" || playbackState === "playing" || motionInferenceBusy || importingMotionClip || motionFrames.length < 2}>PLAY</button>
            <button onClick={pauseMotion} disabled={playbackState !== "playing"}>PAUSE</button>
            <button onClick={stopMotion} disabled={playbackState === "stopped" && !motionInferenceBusy}>STOP</button>
          </div>
          <small>Only captured, metadata-validated keyframes are played. Unbounded pose parameters remain zero.</small>
        </section>}
        <section className="mhr-expression-control">
          <label htmlFor="mhr-expression">FACIAL EXPRESSION</label>
          <select id="mhr-expression" value={selectedExpression} onChange={(event) => {
            const index = expressions.indexOf(event.target.value);
            setSelectedExpression(event.target.value);
            setExpressionValue(expressionCoefficients[index] ?? 0);
          }} disabled={safetyState !== "ready" || applyingExpression || applyingPose || applyingIdentity}>{expressions.map((name) => <option key={name} value={name}>{name}</option>)}</select>
          <input aria-label="MHR facial expression coefficient" type="range" min="-1" max="1" step="0.01" value={expressionValue} onChange={(event) => setExpressionValue(Number(event.target.value))} disabled={safetyState !== "ready" || applyingExpression || applyingPose || applyingIdentity}/>
          <output>{expressionValue.toFixed(2)}</output>
          <button className="mhr-retry" onClick={() => void applyExpression()} disabled={safetyState !== "ready" || applyingExpression || applyingPose || applyingIdentity}>{applyingExpression ? "EVALUATING..." : "APPLY EXPRESSION"}</button>
        </section>
      </div>}
      <div className="animation-overlay">{vertexCount ? `${vertexCount.toLocaleString()} VERTICES · NATIVE MHR TOPOLOGY · ONE-SHOT PARAMETRIC INFERENCE` : "WAITING FOR NATIVE MHR MESH"}</div>
      <div className="viewport-help">DRAG TO ORBIT · SCROLL TO ZOOM</div>
    </div>
  );
}
