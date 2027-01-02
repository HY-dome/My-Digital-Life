import { lazy, Suspense, useEffect, useRef, useState, type FormEvent } from "react";
import { Activity, Brain, CircleStop, Cpu, HeartPulse, Pause, Play, Radio, RotateCcw, Waves } from "lucide-react";
import VoiceCommandPanel from "./VoiceCommandPanel";
import SensorCapturePanel from "./SensorCapturePanel";
import LivePoseCapturePanel, { type PoseSkeletonEstimate } from "./LivePoseCapturePanel";
import MhrLandmarkRetargetReviewPanel from "./MhrLandmarkRetargetReviewPanel";
import CognitionPanel from "./CognitionPanel";
import BodyActionExperienceReviewPanel from "./BodyActionExperienceReviewPanel";
import SimulationWorldPanel from "./SimulationWorldPanel";
import MuscleControlPanel from "./MuscleControlPanel";
import type { MhrActionExecution } from "./mhr-action-execution";
import type { MhrGlobalSkeleton } from "./mhr-skeleton-transforms";
import {
  mhrGlobalSkeletonToRigSkeleton,
  createMhrNativeSimulationPoseRequest,
  createMhrNativeSimulationPoseRequestFromPersistedPose
} from "./mhr-native-simulation-rig";
import { MhrNativeSimulationTrajectoryController, type MhrTrajectoryPlaybackState } from "./mhr-native-simulation-trajectory-controller";
import type { TimestampedRigFrame } from "./timestamped-rig-pose-buffer";
import type { MhrSimulationPoseRequest } from "./mhr-simulation-retarget-request";
import type { MhrSimulationPoseResult } from "./MhrNativeViewport";
import type { MhrPoseParameter } from "./mhr-pose-influence";
import { auditMhrSkeleton, type MhrSkeletonAudit } from "./mhr-skeleton-audit";

const MhrNativeViewport = lazy(() => import("./MhrNativeViewport"));

type LifeState = {
  entity_id: string;
  status: string;
  autonomy_enabled: boolean;
  revision: number;
  last_action: string;
  execution_id?: string | null;
  execution_status?: string;
  execution_revision?: number;
};

type PlanItem = {
  plan_id: string;
  title: string;
  status: string;
  approval_required: boolean;
  steps: Array<{ step_id: string; ordinal: number; action: string; status: string }>;
};

type ActivePlanExecution = {
  planId: string;
  executionId: string;
  revision: number;
  stepId: string;
  action: string;
};

const actions = ["IDLE", "WALK", "TURN", "SIT", "STAND", "WAVE", "LOOK"];
const actionLabels: Record<string, string> = {
  IDLE: "待机", WALK: "行走", TURN: "转身", SIT: "坐下",
  STAND: "站立", WAVE: "挥手", LOOK: "观察",
  PAUSE: "暂停", RESUME: "恢复运行", STOP: "停止", RESET: "重置",
};
const statusLabels: Record<string, string> = {
  IDLE: "待机", ACTIVE: "运行中", RUNNING: "运行中",
  PAUSED: "已暂停", STOPPED: "已停止", NOT_INITIALIZED: "尚未初始化",
  queued: "排队中", running: "执行中", paused: "已暂停",
  completed: "已完成", failed: "失败", cancelled: "已取消",
  approved: "已审批", proposed: "待审核",
};
const displayAction = (value?: string | null) => value ? actionLabels[value] ?? value : "—";
const displayStatus = (value?: string | null) => value ? statusLabels[value] ?? value : "—";

export default function App() {
  const [apiToken, setApiToken] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [bootstrapToken, setBootstrapToken] = useState("");
  const [authBusy, setAuthBusy] = useState(false);
  const [life, setLife] = useState<LifeState | null>(null);
  const [skeletonSyncKey, setSkeletonSyncKey] = useState<string | null>(null);
  const [simulationObjectId, setSimulationObjectId] = useState<string | null>(null);
  const [mhrRigId, setMhrRigId] = useState<string | null>(null);
  const [skeletonAudit, setSkeletonAudit] = useState<MhrSkeletonAudit | null>(null);
  const [simulationPoseRequest, setSimulationPoseRequest] = useState<MhrSimulationPoseRequest | null>(null);
  const [simulationPoseStatus, setSimulationPoseStatus] = useState("尚未执行 MHR 姿态回读验证");
  const [multiViewPoseEstimate, setMultiViewPoseEstimate] = useState<PoseSkeletonEstimate | null>(null);
  const [mhrPoseParameters, setMhrPoseParameters] = useState<MhrPoseParameter[]>([]);
  const [serverPoseBusy, setServerPoseBusy] = useState(false);
  const serverPoseBridgeBusyRef = useRef(false);
  const [trajectoryFrames, setTrajectoryFrames] = useState<TimestampedRigFrame[]>([]);
  const [trajectoryRecording, setTrajectoryRecording] = useState(false);
  const [trajectoryPlaybackState, setTrajectoryPlaybackState] = useState<MhrTrajectoryPlaybackState>("idle");
  const [trajectoryPumpRevision, setTrajectoryPumpRevision] = useState(0);
  const trajectoryFramesRef = useRef<TimestampedRigFrame[]>([]);
  const trajectoryRecordingRef = useRef(false);
  const trajectoryControllerRef = useRef<MhrNativeSimulationTrajectoryController | null>(null);
  const mhrRestSkeletonRef = useRef<MhrGlobalSkeleton | null>(null);
  const mhrLatestSkeletonRef = useRef<MhrGlobalSkeleton | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("等待创建数字生命实例");
  const [actionRequest, setActionRequest] = useState<{ requestId: string; action: string } | null>(null);
  const [plans, setPlans] = useState<PlanItem[]>([]);
  const [activePlanExecution, setActivePlanExecution] = useState<ActivePlanExecution | null>(null);
  const activePlanExecutionRef = useRef<ActivePlanExecution | null>(null);
  const executionSyncRef = useRef<Promise<void>>(Promise.resolve());
  const registryRevisionRef = useRef<Record<string, number>>({});
  const mhrSyncContextRef = useRef<{
    entityId: string;
    simulationId: string;
    objectId: string;
    rigId: string | null;
    revision: number;
    enabled: boolean;
  } | null>(null);
  const mhrSyncQueueRef = useRef<Promise<void>>(Promise.resolve());
  const mhrPendingSkeletonRef = useRef<MhrGlobalSkeleton | null>(null);
  const mhrSyncTimerRef = useRef<number | null>(null);
  const mhrLastPersistedAtRef = useRef(0);

  useEffect(() => {
    if (trajectoryPlaybackState !== "playing") return;
    let animationFrame = 0;
    const tick = () => {
      const controller = trajectoryControllerRef.current;
      if (!controller) {
        setTrajectoryPlaybackState("stopped");
        return;
      }
      controller.pump(performance.now());
      if (controller.state === "playing") {
        // Keep the watchdog clock alive while a viewport request is in flight.
        animationFrame = window.requestAnimationFrame(tick);
      } else {
        setTrajectoryPlaybackState(controller.state);
      }
    };
    animationFrame = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(animationFrame);
  }, [trajectoryPlaybackState, trajectoryPumpRevision]);

  function updateActivePlanExecution(value: ActivePlanExecution | null) {
    activePlanExecutionRef.current = value;
    setActivePlanExecution(value);
  }

  async function apiFetch(input: RequestInfo | URL, init: RequestInit = {}) {
    const headers = new Headers(init.headers);
    headers.set("Authorization", `Bearer ${apiToken}`);
    const response = await fetch(input, { ...init, headers });
    if (response.status === 401) {
      setApiToken("");
      setPassword("");
      setLife(null);
      setSkeletonSyncKey(null);
      setSimulationObjectId(null);
      setMhrRigId(null);
      setSkeletonAudit(null);
      setMultiViewPoseEstimate(null);
      setMhrPoseParameters([]);
      trajectoryControllerRef.current?.stop();
      trajectoryControllerRef.current = null;
      trajectoryRecordingRef.current = false;
      trajectoryFramesRef.current = [];
      setTrajectoryRecording(false);
      setTrajectoryFrames([]);
      setTrajectoryPlaybackState("stopped");
      setSimulationPoseRequest(null);
      mhrRestSkeletonRef.current = null;
      mhrLatestSkeletonRef.current = null;
      mhrSyncContextRef.current = null;
      mhrPendingSkeletonRef.current = null;
      if (mhrSyncTimerRef.current !== null) window.clearTimeout(mhrSyncTimerRef.current);
      mhrSyncTimerRef.current = null;
      setMessage("API 访问令牌无效或已失效，请重新输入。");
    }
    return response;
  }

  async function loginAccount(event: FormEvent) {
    event.preventDefault();
    setAuthBusy(true);
    try {
      const response = await fetch("/api/v1/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password })
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail ?? "登录失败");
      setApiToken(data.access_token as string);
      setPassword("");
      setMessage(`已登录账户：${data.user.username}`);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "登录失败");
    } finally {
      setAuthBusy(false);
    }
  }

  async function registerAccount(event: FormEvent) {
    event.preventDefault();
    setAuthBusy(true);
    try {
      const response = await fetch("/api/v1/auth/register", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ bootstrap_token: bootstrapToken, username, password })
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail ?? "账户创建失败");
      setBootstrapToken("");
      const login = await fetch("/api/v1/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password })
      });
      const session = await login.json();
      if (!login.ok) throw new Error(session.detail ?? "账户已创建，但登录失败");
      setApiToken(session.access_token as string);
      setPassword("");
      setMessage(`账户已创建并登录：${session.user.username}`);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "账户创建失败");
    } finally {
      setAuthBusy(false);
    }
  }

  async function loadMhrActionRegistry(modelFamily: string) {
    if (!life) return null;
    const query = new URLSearchParams({ model_family: modelFamily });
    const response = await apiFetch(`/api/v1/life/${life.entity_id}/action-registries?${query.toString()}`);
    if (response.status === 404) {
      registryRevisionRef.current[modelFamily] = 0;
      return null;
    }
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail ?? "无法读取云端动作注册表");
    registryRevisionRef.current[modelFamily] = data.revision as number;
    return { document: data.document as string, revision: data.revision as number };
  }

  async function saveMhrActionRegistry(modelFamily: string, document: string) {
    if (!life) throw new Error("请先创建数字生命实例");
    const expectedRevision = registryRevisionRef.current[modelFamily] ?? 0;
    const response = await apiFetch(`/api/v1/life/${life.entity_id}/action-registries`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ document, expected_revision: expectedRevision })
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail ?? "云端动作注册表保存失败");
    registryRevisionRef.current[modelFamily] = data.revision as number;
    return data.revision as number;
  }

  function handleMhrSkeletonFrame(skeleton: MhrGlobalSkeleton) {
    if (serverPoseBridgeBusyRef.current || serverPoseBusy || simulationPoseRequest) return;
    const context = mhrSyncContextRef.current;
    try {
      setSkeletonAudit(auditMhrSkeleton(skeleton));
    } catch (error) {
      setSkeletonAudit(null);
      if (context?.enabled) {
        setMessage(error instanceof Error ? `MHR 骨架结构校验失败：${error.message}` : "MHR 骨架结构校验失败");
      }
      return;
    }
    mhrLatestSkeletonRef.current = skeleton;
    const activePlayback = trajectoryControllerRef.current?.state;
    if (trajectoryRecordingRef.current && activePlayback !== "playing" && activePlayback !== "paused") {
      try {
        const rig = mhrGlobalSkeletonToRigSkeleton(skeleton);
        const previous = trajectoryFramesRef.current;
        const timestampMs = Math.max(performance.now(), (previous[previous.length - 1]?.timestampMs ?? -Infinity) + 0.01);
        const next = [...previous, { timestampMs, skeleton: rig }].slice(-600);
        trajectoryFramesRef.current = next;
        setTrajectoryFrames(next);
        if (next.length >= 600) {
          trajectoryRecordingRef.current = false;
          setTrajectoryRecording(false);
          setSimulationPoseStatus("轨迹已达到 600 帧安全上限，录制自动停止");
        }
      } catch (error) {
        trajectoryRecordingRef.current = false;
        setTrajectoryRecording(false);
        setSimulationPoseStatus(error instanceof Error ? `轨迹录制停止：${error.message}` : "轨迹录制停止");
      }
    }
    if (!mhrRestSkeletonRef.current) mhrRestSkeletonRef.current = skeleton;
    if (!context || !context.enabled) return;
    mhrPendingSkeletonRef.current = skeleton;
    if (mhrSyncTimerRef.current !== null) return;
    const elapsed = Date.now() - mhrLastPersistedAtRef.current;
    const delay = Math.max(0, 500 - elapsed);
    mhrSyncTimerRef.current = window.setTimeout(() => {
      mhrSyncTimerRef.current = null;
      const latestSkeleton = mhrPendingSkeletonRef.current;
      mhrPendingSkeletonRef.current = null;
      if (!latestSkeleton || mhrSyncContextRef.current !== context || !context.enabled) return;
      mhrSyncQueueRef.current = mhrSyncQueueRef.current.then(async () => {
        if (mhrSyncContextRef.current !== context || !context.enabled) return;
        if (!context.rigId) {
          const registerResponse = await apiFetch(
            `/api/v1/life/${context.entityId}/simulations/${context.simulationId}/objects/${context.objectId}/mhr-rig`,
            {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ skeleton: latestSkeleton, joint_limits: {} })
            }
          );
          const registered = await registerResponse.json();
          if (!registerResponse.ok) {
            throw new Error(registered.detail ?? "MHR 骨骼注册失败");
          }
          context.rigId = registered.rig_id as string;
          setMhrRigId(context.rigId);
        }
        const frameResponse = await apiFetch(
          `/api/v1/life/${context.entityId}/simulations/${context.simulationId}/mhr-rigs/${context.rigId}/frames`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              expected_revision: context.revision,
              skeleton: latestSkeleton
            })
          }
        );
        const frame = await frameResponse.json();
        if (!frameResponse.ok) {
          throw new Error(frame.detail ?? "MHR 姿态持久化失败");
        }
        context.revision = frame.revision as number;
        mhrLastPersistedAtRef.current = Date.now();
        setMessage(`MHR 骨骼已同步 · ${frame.source_skeleton_joint_count} 关节 · 版本 ${context.revision}`);
      }).catch((error) => {
        setMessage(error instanceof Error ? `MHR 同步暂停：${error.message}` : "MHR 骨骼同步失败");
      });
    }, delay);
  }

  function startTrajectoryRecording() {
    if (simulationPoseRequest) {
      setSimulationPoseStatus("当前仍有 MHR 姿态请求在途，请完成后再开始录制");
      return;
    }
    if (!skeletonAudit || skeletonAudit.jointCount !== 127 || !mhrRestSkeletonRef.current) {
      setSimulationPoseStatus("需要先通过 127 关节骨架审计，才能录制轨迹");
      return;
    }
    if (trajectoryControllerRef.current && ["playing", "paused"].includes(trajectoryControllerRef.current.state)) {
      setSimulationPoseStatus("请先停止当前轨迹播放");
      return;
    }
    trajectoryFramesRef.current = [];
    setTrajectoryFrames([]);
    trajectoryRecordingRef.current = true;
    setTrajectoryRecording(true);
    setSimulationPoseStatus("正在录制 MHR 原生骨架轨迹");
  }

  function stopTrajectoryRecording() {
    trajectoryRecordingRef.current = false;
    setTrajectoryRecording(false);
    setSimulationPoseStatus(`轨迹录制结束 · 共采集 ${trajectoryFramesRef.current.length} 帧`);
  }

  function startTrajectoryPlayback() {
    const rest = mhrRestSkeletonRef.current;
    const frames = trajectoryFramesRef.current;
    if (simulationPoseRequest) {
      setSimulationPoseStatus("当前仍有 MHR 姿态请求在途，请等待完成后再启动连续播放");
      return;
    }
    if (!rest || !skeletonAudit || skeletonAudit.jointCount !== 127 || frames.length < 2) {
      setSimulationPoseStatus("连续播放至少需要有效的 127 关节基准和两帧已录制轨迹");
      return;
    }
    try {
      const controller = new MhrNativeSimulationTrajectoryController({
        frames,
        targetRest: mhrGlobalSkeletonToRigSkeleton(rest),
        options: {
          requestIdPrefix: `mhr-playback-${crypto.randomUUID()}`,
          onRequest: (request, frameIndex) => {
            setSimulationPoseRequest(request);
            setSimulationPoseStatus(`连续播放中 · 正在应用第 ${frameIndex + 1}/${frames.length} 帧`);
          },
          onCancelRequest: requestId => {
            if (requestId) {
              setSimulationPoseRequest(current => current?.requestId === requestId ? null : current);
            }
          },
          onError: error => setSimulationPoseStatus(`连续播放失败：${error.message}`)
        }
      });
      trajectoryControllerRef.current = controller;
      controller.start(performance.now());
      setTrajectoryPlaybackState("playing");
      setSimulationPoseStatus(`开始连续播放 · 共 ${frames.length} 帧`);
    } catch (error) {
      setTrajectoryPlaybackState("error");
      setSimulationPoseStatus(error instanceof Error ? `轨迹校验失败：${error.message}` : "轨迹校验失败");
    }
  }

  function pauseTrajectoryPlayback() {
    trajectoryControllerRef.current?.pause(performance.now());
    setTrajectoryPlaybackState(trajectoryControllerRef.current?.state ?? "paused");
  }

  function resumeTrajectoryPlayback() {
    trajectoryControllerRef.current?.resume(performance.now());
    setTrajectoryPlaybackState(trajectoryControllerRef.current?.state ?? "playing");
  }

  function stopTrajectoryPlayback() {
    trajectoryControllerRef.current?.stop();
    trajectoryControllerRef.current = null;
    setSimulationPoseRequest(null);
    setTrajectoryPlaybackState("stopped");
    setSimulationPoseStatus("连续轨迹播放已停止");
  }

  function requestMhrPoseRoundTrip() {
    const playbackState = trajectoryControllerRef.current?.state;
    if (simulationPoseRequest || playbackState === "playing" || playbackState === "paused") {
      setSimulationPoseStatus("当前 MHR 姿态请求或连续播放尚未结束，请稍后再进行单次回读");
      return;
    }
    const rest = mhrRestSkeletonRef.current;
    const current = mhrLatestSkeletonRef.current;
    if (!rest || !current) {
      setSimulationPoseStatus("等待有效的 MHR 基准骨架与当前骨架");
      return;
    }
    try {
      const request = createMhrNativeSimulationPoseRequest({
        requestId: crypto.randomUUID(),
        targetRest: mhrGlobalSkeletonToRigSkeleton(rest),
        targetCurrent: mhrGlobalSkeletonToRigSkeleton(current)
      });
      setSimulationPoseRequest(request);
      setSimulationPoseStatus("已提交单次姿态逆解与真实 MHR 变形回读请求");
    } catch (error) {
      setSimulationPoseStatus(error instanceof Error ? `姿态请求构建失败：${error.message}` : "姿态请求构建失败");
    }
  }

  async function applyPersistedServerBodyPoseToMhr() {
    const context = mhrSyncContextRef.current;
    const rest = mhrRestSkeletonRef.current;
    const playbackState = trajectoryControllerRef.current?.state;
    if (!context || !context.enabled || !context.rigId || !rest) {
      setSimulationPoseStatus("服务端 MHR 骨架尚未注册或首帧尚未持久化");
      return;
    }
    if (simulationPoseRequest || playbackState === "playing" || playbackState === "paused") {
      setSimulationPoseStatus("当前存在 MHR 姿态请求或连续播放，请完成后再读取服务端姿态");
      return;
    }
    if (mhrSyncTimerRef.current !== null || mhrPendingSkeletonRef.current) {
      setSimulationPoseStatus("当前 MHR 骨架帧仍在同步，请稍后重试，避免读取旧版本");
      return;
    }
    serverPoseBridgeBusyRef.current = true;
    let requestQueued = false;
    setServerPoseBusy(true);
    try {
      await mhrSyncQueueRef.current;
      if (mhrSyncContextRef.current !== context || !context.enabled || !context.rigId) {
        throw new Error("MHR 同步上下文已变化，请重新选择当前生命实例");
      }
      const response = await apiFetch(
        `/api/v1/life/${context.entityId}/simulations/${context.simulationId}/mhr-rigs/${context.rigId}/pose`
      );
      const document = await response.json();
      if (!response.ok) throw new Error(document.detail ?? "读取服务端身体姿态失败");
      const revision = document?.pose?.revision;
      const request = createMhrNativeSimulationPoseRequestFromPersistedPose({
        requestId: crypto.randomUUID(),
        document,
        targetRest: mhrGlobalSkeletonToRigSkeleton(rest)
      });
      if (!Number.isSafeInteger(revision) || revision < 1) {
        throw new Error("服务端身体姿态版本无效");
      }
      context.revision = revision;
      setSimulationPoseRequest(request);
      requestQueued = true;
      setSimulationPoseStatus(`已读取服务端姿态版本 ${revision}，正在通过 MHR Runtime 应用并回读真实网格`);
    } catch (error) {
      setSimulationPoseStatus(error instanceof Error ? `服务端姿态回读失败：${error.message}` : "服务端姿态回读失败");
    } finally {
      setServerPoseBusy(false);
      if (!requestQueued) serverPoseBridgeBusyRef.current = false;
    }
  }

  function handleSimulationPoseResult(result: MhrSimulationPoseResult) {
    // Only the currently outstanding request may update UI or playback state.
    // This also prevents a late response from a stopped session being shown as current.
    if (!simulationPoseRequest || result.requestId !== simulationPoseRequest.requestId) return;
    serverPoseBridgeBusyRef.current = false;
    setSimulationPoseRequest(null);
    const acknowledged = trajectoryControllerRef.current?.acknowledge({
      requestId: result.requestId,
      status: result.status,
      solveResidualRms: result.solve?.residual_rms,
      roundTripPositionRmsM: result.roundTrip?.position_rms_m,
      rotationMaxDegrees: result.roundTrip?.rotation_max_degrees,
      detail: result.detail
    }) ?? false;
    if (acknowledged) {
      setTrajectoryPumpRevision(revision => revision + 1);
      const controller = trajectoryControllerRef.current;
      if (controller) setTrajectoryPlaybackState(controller.state);
      const metrics = controller?.metrics;
      if (result.status === "failed") {
        setSimulationPoseStatus(`连续播放失败：${result.detail ?? "MHR 姿态应用失败"}`);
      } else if (controller?.state === "completed") {
        setSimulationPoseStatus(`连续播放完成 · ${metrics?.appliedFrames ?? 0} 帧 · 位置 RMS ${(metrics?.lastRoundTripPositionRmsM ?? 0).toFixed(5)} m · 旋转最大误差 ${(metrics?.lastRotationMaxDegrees ?? 0).toFixed(2)}°`);
      } else {
        setSimulationPoseStatus(`连续播放进度 · ${metrics?.appliedFrames ?? 0}/${controller?.totalFrames ?? 0} 帧 · 最近位置 RMS ${(metrics?.lastRoundTripPositionRmsM ?? 0).toFixed(5)} m`);
      }
      return;
    }
    if (result.status === "failed") {
      setSimulationPoseStatus(`回读失败：${result.detail ?? "未知错误"}`);
      return;
    }
    setSimulationPoseStatus(
      `回读完成 · 参数拟合 RMS ${(result.solve?.residual_rms ?? 0).toFixed(5)} · 位置 RMS ${(result.roundTrip?.position_rms_m ?? 0).toFixed(5)} m · 旋转最大误差 ${(result.roundTrip?.rotation_max_degrees ?? 0).toFixed(2)}°`
    );
  }

  async function logoutAccount() {
    try {
      if (activePlanExecutionRef.current) await command("STOP");
      await apiFetch("/api/v1/auth/logout", { method: "POST" });
    } finally {
      setApiToken("");
      setLife(null);
      setSkeletonSyncKey(null);
      setSimulationObjectId(null);
      setSkeletonAudit(null);
      setMultiViewPoseEstimate(null);
      trajectoryControllerRef.current?.stop();
      trajectoryControllerRef.current = null;
      trajectoryRecordingRef.current = false;
      trajectoryFramesRef.current = [];
      setTrajectoryRecording(false);
      setTrajectoryFrames([]);
      setTrajectoryPlaybackState("stopped");
      setSimulationPoseRequest(null);
      mhrRestSkeletonRef.current = null;
      mhrLatestSkeletonRef.current = null;
      mhrSyncContextRef.current = null;
      mhrPendingSkeletonRef.current = null;
      if (mhrSyncTimerRef.current !== null) window.clearTimeout(mhrSyncTimerRef.current);
      mhrSyncTimerRef.current = null;
      setActionRequest(null);
      setPlans([]);
      updateActivePlanExecution(null);
      setMessage("已安全退出账户");
    }
  }

  async function initializeSandboxForLife(entityId: string) {
    setSimulationObjectId(null);
    setSkeletonAudit(null);
    setMultiViewPoseEstimate(null);
    setMhrPoseParameters([]);
    mhrRestSkeletonRef.current = null;
    mhrLatestSkeletonRef.current = null;
    setMhrRigId(null);
    const simulationResponse = await apiFetch(`/api/v1/life/${entityId}/simulations`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        scene_name: "digital-life-primary",
        seed: Math.trunc(Date.now() % 2147483647),
        world_state: { schema: "digital-life.sandbox.v1", coordinate_units: "meters" }
      })
    });
    const simulation = await simulationResponse.json();
    if (!simulationResponse.ok) throw new Error(simulation.detail ?? "仿真环境创建失败");
    const objectResponse = await apiFetch(
      `/api/v1/life/${entityId}/simulations/${simulation.simulation_id}/objects`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          kind: "agent",
          name: "primary-digital-human",
          properties: { source: "mhr-native-runtime", control: "sandbox-only" },
          position: { x: 0, y: 0, z: 0 }
        })
      }
    );
    const agent = await objectResponse.json();
    if (!objectResponse.ok) throw new Error(agent.detail ?? "数字人仿真实体创建失败");
    mhrSyncContextRef.current = {
      entityId,
      simulationId: simulation.simulation_id as string,
      objectId: agent.object_id as string,
      rigId: null,
      revision: 0,
      enabled: true
    };
    mhrLastPersistedAtRef.current = 0;
    setSimulationObjectId(agent.object_id as string);
    setSkeletonSyncKey(simulation.simulation_id as string);
    setMessage("仿真环境已就绪；等待 MHR 骨骼注册与姿态同步");
  }

  async function createLife() {
    setBusy(true);
    try {
      const response = await apiFetch("/api/v1/life", { method: "POST" });
      if (!response.ok) throw new Error("API unavailable");
      const state = await response.json() as LifeState;
      setLife(state);
      setPlans([]);
      setMessage("数字生命实例已创建；正在初始化独立仿真环境");
      await initializeSandboxForLife(state.entity_id);
      const planResponse = await apiFetch("/api/v1/life/" + state.entity_id + "/plans");
      if (planResponse.ok) setPlans(await planResponse.json() as PlanItem[]);
    } catch (error) {
      setMessage(error instanceof Error ? `数字生命已创建，但仿真初始化未完成：${error.message}` : "无法连接 API。请先启动后端服务。");
    } finally {
      setBusy(false);
    }
  }

  async function resetLife() {
    if (!life) return;
    setBusy(true);
    try {
      const response = await apiFetch(`/api/v1/life/${life.entity_id}/reset`, { method: "POST" });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail ?? "Reset failed");
      setLife(data as LifeState);
      if (mhrSyncContextRef.current) mhrSyncContextRef.current.enabled = true;
      setActionRequest({ requestId: crypto.randomUUID(), action: "RESET" });
      setMessage("实例已重置；3D 安全门禁已重新开放，自主模式仍然关闭");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "重置失败");
    } finally {
      setBusy(false);
    }
  }

  async function command(action: string): Promise<boolean> {
    if (!life) return false;
    setBusy(true);
    try {
      const requestId = crypto.randomUUID();
      const response = await apiFetch(`/api/v1/life/${life.entity_id}/commands`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, request_id: requestId, parameters: {} })
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail ?? "Command failed");
      setLife(data as LifeState);
      if (mhrSyncContextRef.current && (action === "STOP" || action === "PAUSE")) {
        mhrSyncContextRef.current.enabled = false;
        mhrPendingSkeletonRef.current = null;
        if (mhrSyncTimerRef.current !== null) window.clearTimeout(mhrSyncTimerRef.current);
        mhrSyncTimerRef.current = null;
      }
      if (mhrSyncContextRef.current && action === "RESUME") mhrSyncContextRef.current.enabled = true;
      if (action === "STOP") updateActivePlanExecution(null);
      const request = { requestId, action };
      setActionRequest(request);
      setMessage(`指令已接收：${action} · 正在请求 MHR 视口执行`);
      return true;
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "指令失败");
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function startPlanExecution(plan: PlanItem) {
    if (!life || busy || activePlanExecutionRef.current) return;
    setBusy(true);
    try {
      const preflightResponse = await apiFetch("/api/v1/life/" + life.entity_id + "/plans/" + plan.plan_id + "/execution-preflight");
      const preflight = await preflightResponse.json();
      if (!preflightResponse.ok) throw new Error(preflight.detail ?? "执行前检查失败");
      if (!preflight.ready) {
        const labels: Record<string, string> = {
          server_side_action_dispatcher_not_available: "服务端动作分发器尚未实现",
          plan_not_owner_approved: "计划尚未获得主人批准",
          owner_approval_audit_missing: "缺少有效的主人审批记录",
          autonomy_must_remain_disabled: "必须保持自主执行关闭",
          another_execution_is_active: "已有其他执行任务处于活动状态",
          plan_has_no_steps: "计划没有可执行步骤"
        };
        const blockers = (preflight.blockers as string[]).map(item =>
          labels[item] ?? (item.startsWith("step_") ? "步骤限制：" + item : item)
        );
        throw new Error("计划暂不可执行：" + blockers.join("；"));
      }
      const response = await apiFetch("/api/v1/life/" + life.entity_id + "/plans/" + plan.plan_id + "/execute", { method: "POST" });
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail ?? "计划启动失败");
      const step = result.current_step as { step_id: string; action: string };
      const active = {
        planId: plan.plan_id,
        executionId: result.execution_id as string,
        revision: result.revision as number,
        stepId: step.step_id,
        action: step.action
      };
      updateActivePlanExecution(active);
      setActionRequest({ requestId: active.executionId + ":" + active.stepId, action: step.action });
      setMessage("已由主人启动计划：" + plan.title + " · 当前步骤 " + step.action);
      const list = await apiFetch("/api/v1/life/" + life.entity_id + "/plans");
      if (list.ok) setPlans(await list.json() as PlanItem[]);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "计划执行启动失败");
    } finally {
      setBusy(false);
    }
  }

  function handleActionExecution(execution: MhrActionExecution) {
    const planContext = activePlanExecutionRef.current;
    if (planContext && execution.requestId === planContext.executionId + ":" + planContext.stepId) {
      if (!["completed", "failed", "cancelled"].includes(execution.status)) return;
      const entityId = life?.entity_id;
      if (!entityId) return;
      executionSyncRef.current = executionSyncRef.current.then(async () => {
        const response = await apiFetch(
          "/api/v1/life/" + entityId + "/plans/" + planContext.planId + "/executions/" + planContext.executionId + "/step-result",
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              status: execution.status,
              revision: planContext.revision,
              detail: execution.detail ?? "MHR client reported the step result."
            })
          }
        );
        const result = await response.json();
        if (response.ok && result.next_step) {
          const step = result.next_step as { step_id: string; action: string };
          const next = {
            ...planContext,
            revision: result.revision as number,
            stepId: step.step_id,
            action: step.action
          };
          updateActivePlanExecution(next);
          setActionRequest({ requestId: next.executionId + ":" + step.step_id, action: step.action });
          setMessage("步骤完成，开始下一步：" + displayAction(step.action));
        } else if (response.ok) {
          updateActivePlanExecution(null);
          setMessage("计划执行结束：" + displayStatus(result.status) + " · 结果来自 MHR 客户端报告，尚未独立验证");
          const list = await apiFetch("/api/v1/life/" + entityId + "/plans");
          if (list.ok) setPlans(await list.json() as PlanItem[]);
          const state = await apiFetch("/api/v1/life/" + entityId);
          if (state.ok) setLife(await state.json() as LifeState);
        } else if (response.status !== 409) {
          setMessage("计划步骤结果同步失败：HTTP " + response.status);
        }
      }).catch(() => setMessage("计划执行结果同步失败：无法连接 API"));
      return;
    }
    const label = displayAction(execution.action);
    if (execution.status === "completed") {
      const evidence = execution.poseEvidence;
      setMessage(evidence
        ? `动画播放结束：${label} · 已收到 ${evidence.returnedSkeleton.jointCount} 个骨架关节的最终帧数据 · 姿态是否达到目标尚未验证`
        : `动画播放结束：${label} · 未取得最终骨架证据 · 姿态未验证`);
    } else if (execution.status === "failed") {
      setMessage(`3D 动作失败：${label} · ${execution.detail ?? "未知原因"}`);
    } else if (execution.status === "cancelled") {
      setMessage(`3D 动作已取消：${label} · ${execution.detail ?? ""}`);
    } else if (execution.status === "paused") {
      setMessage(`3D 动作已暂停：${label} · ${execution.detail ?? "用户暂停"}`);
    } else {
      setMessage(`3D 动作执行中：${label} · ${displayStatus(execution.status)}`);
    }

    const entityId = life?.entity_id;
    if (!entityId || (execution.status === "queued" && execution.revision === 0)) return;
    executionSyncRef.current = executionSyncRef.current.then(async () => {
      const response = await apiFetch(`/api/v1/life/${entityId}/executions/${encodeURIComponent(execution.requestId)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          status: execution.status,
          revision: execution.revision,
          detail: execution.detail
        })
      });
      if (response.ok) {
        setLife(await response.json() as LifeState);
      } else if (response.status !== 409) {
        setMessage(`执行状态同步失败：HTTP ${response.status}`);
      }
    }).catch(() => setMessage("执行状态同步失败：无法连接 API"));
  }

  useEffect(() => {
    if (!life) return;
    const refresh = async () => {
      const [stateResponse, planResponse] = await Promise.all([
        apiFetch("/api/v1/life/" + life.entity_id),
        apiFetch("/api/v1/life/" + life.entity_id + "/plans")
      ]);
      if (stateResponse.ok) setLife(await stateResponse.json() as LifeState);
      if (planResponse.ok) setPlans(await planResponse.json() as PlanItem[]);
    };
    void refresh();
    const timer = window.setInterval(() => void refresh(), 5000);
    return () => window.clearInterval(timer);
  }, [life?.entity_id]);

  if (!apiToken) {
    return (
      <main className="shell">
        <header className="topbar">
          <div className="brand"><span className="brand-mark">◈</span><div><strong>MY DIGITAL LIFE</strong><small>安全账户访问</small></div></div>
          <div className="connection"><span className="pulse" /> 账户入口 <b>已锁定</b></div>
        </header>
        <section className="hero">
          <div className="eyebrow"><span /> 个人数字生命账户</div>
          <h1>登录 <em>数字生命</em></h1>
          <p>使用独立账户访问你的数字生命实例。账户令牌只保存在当前页面内存中，刷新后需要重新登录。</p>
        </section>
        <section className="panel auth-panel">
          <div className="panel-head"><span><Radio size={15}/> 账户登录</span><span className="live-tag">8 小时会话</span></div>
          <form className="auth-form" onSubmit={loginAccount}>
            <label htmlFor="account-username">账户名称</label>
            <input id="account-username" autoComplete="username" value={username} onChange={event => setUsername(event.target.value)} placeholder="输入账户名称" />
            <label htmlFor="account-password">账户密码</label>
            <input id="account-password" type="password" autoComplete="current-password" value={password} onChange={event => setPassword(event.target.value)} placeholder="至少 12 个字符" />
            <button className="primary wide" type="submit" disabled={authBusy || username.trim().length < 3 || password.length < 12}>{authBusy ? "正在验证..." : "登录控制中心"}</button>
          </form>
          <div className="auth-divider">首次使用 · 创建账户</div>
          <form className="auth-form" onSubmit={registerAccount}>
            <label htmlFor="bootstrap-token">部署初始化密钥 API_AUTH_TOKEN</label>
            <input id="bootstrap-token" type="password" autoComplete="off" value={bootstrapToken} onChange={event => setBootstrapToken(event.target.value)} placeholder="仅首次创建账户时需要" />
            <button className="secondary wide" type="submit" disabled={authBusy || bootstrapToken.trim().length < 32 || username.trim().length < 3 || password.length < 12}>创建账户并登录</button>
          </form>
          <p className="auth-note">账户创建需要部署者提供的初始化密钥。密码使用 scrypt 哈希保存；登录令牌有效期为 8 小时，不会写入浏览器持久化存储。请勿通过不可信网络传输初始化密钥或密码。</p>
          <p className="console-message">{message}</p>
        </section>
        <footer><span>MY DIGITAL LIFE © 2026</span><span>生命实例按账户隔离 · 会话仅存于内存</span></footer>
      </main>
    );
  }

  return (
    <main className="shell">
      <header className="topbar">
        <div className="brand"><span className="brand-mark">◈</span><div><strong>MY DIGITAL LIFE</strong><small>虚拟生命模拟 / 0.1.0</small></div></div>
        <div className="connection"><span className="pulse" /> 模拟核心 <b>本地</b><button className="logout-button" onClick={logoutAccount}>退出账户</button></div>
      </header>

      <section className="hero">
        <div className="eyebrow"><span /> 数字生命控制系统</div>
        <h1>数字生命 <em>控制中心</em></h1>
        <p>一个持续演进的虚拟生命系统。身体、认知、记忆与世界，将在同一运行时中逐步连接。</p>
      </section>

      <section className="dashboard">
        <div className="viewport panel">
          <div className="panel-head"><span><Activity size={15}/> 01 / 人体三维视口</span><span className="live-tag">服务状态见视口检查</span></div>
          <Suspense fallback={<div className="human-viewport viewport-loading"><span className="pulse" />正在加载 3D 渲染模块…</div>}>
            <MhrNativeViewport actionRequest={actionRequest} onActionExecution={handleActionExecution} storageNamespace={username} registrySync={{ load: loadMhrActionRegistry, save: saveMhrActionRegistry }} skeletonSyncKey={skeletonSyncKey} onSkeletonFrame={handleMhrSkeletonFrame} onPoseParameters={setMhrPoseParameters} simulationPoseRequest={simulationPoseRequest} onSimulationPoseResult={handleSimulationPoseResult} />
          </Suspense>
          <div className="viewport-foot"><span>目标模型：MHR 参数化人体 · LOD 1</span><span>目标渲染：MHR 原生表面</span></div>
          <div className="skeleton-audit-foot"><span>骨架结构：{skeletonAudit ? `${skeletonAudit.jointCount} 关节 · 根 ${skeletonAudit.rootName} · 深度 ${skeletonAudit.maxDepth} · 叶节点 ${skeletonAudit.leafCount} · 分支 ${skeletonAudit.branchCount}` : "等待有效 MHR 骨架帧"}</span><span>{skeletonAudit ? (skeletonAudit.jointCount === 127 ? "数量符合预期" : "关节数量待核验") : "结构未验证"}</span></div>
          <div className="skeleton-audit-foot"><span>{simulationPoseStatus}</span><button className="secondary" onClick={requestMhrPoseRoundTrip} disabled={!skeletonAudit || skeletonAudit.jointCount !== 127 || busy || !!simulationPoseRequest || trajectoryPlaybackState === "playing" || trajectoryPlaybackState === "paused"}>验证当前姿态回读</button></div>
          <div className="skeleton-audit-foot"><span>服务端身体姿态 → MHR 原生网格</span><button className="secondary" onClick={applyPersistedServerBodyPoseToMhr} disabled={!skeletonAudit || skeletonAudit.jointCount !== 127 || !life || busy || serverPoseBusy || !!simulationPoseRequest || trajectoryPlaybackState === "playing" || trajectoryPlaybackState === "paused"}>{serverPoseBusy ? "正在读取…" : "读取服务端姿态并应用"}</button></div>
          <div className="skeleton-audit-foot">
            <span>轨迹采集：{trajectoryFrames.length} 帧 · {trajectoryRecording ? "录制中" : trajectoryPlaybackState === "playing" ? "播放中" : trajectoryPlaybackState === "paused" ? "已暂停" : trajectoryPlaybackState === "completed" ? "已完成" : "待机"}</span>
            {!trajectoryRecording
              ? <button className="secondary" onClick={startTrajectoryRecording} disabled={!skeletonAudit || skeletonAudit.jointCount !== 127 || !!simulationPoseRequest || trajectoryPlaybackState === "playing" || trajectoryPlaybackState === "paused"}>开始录制轨迹</button>
              : <button className="secondary" onClick={stopTrajectoryRecording}>停止录制</button>}
          </div>
          <div className="skeleton-audit-foot">
            <span>连续播放只回放录制到的 MHR 原生骨架帧</span>
            {trajectoryPlaybackState === "playing" && <button className="secondary" onClick={pauseTrajectoryPlayback}>暂停播放</button>}
            {trajectoryPlaybackState === "paused" && <button className="secondary" onClick={resumeTrajectoryPlayback}>恢复播放</button>}
            {["playing", "paused"].includes(trajectoryPlaybackState)
              ? <button className="secondary" onClick={stopTrajectoryPlayback}>停止播放</button>
              : <button className="secondary" onClick={startTrajectoryPlayback} disabled={trajectoryRecording || trajectoryFrames.length < 2 || !skeletonAudit || skeletonAudit.jointCount !== 127 || !!simulationPoseRequest}>播放轨迹</button>}
          </div>
        </div>

        <aside className="side-stack">
          <div className="panel status-panel">
            <div className="panel-head"><span><HeartPulse size={15}/> 02 / 生命状态</span><span className="dot-status" /></div>
            <div className="status-value">{displayStatus(life?.status ?? "NOT_INITIALIZED")}</div>
            <div className="metrics">
              <div><small>版本</small><strong>{life?.revision ?? "—"}</strong></div>
              <div><small>自主能力</small><strong className="warning">已关闭</strong></div>
              <div><small>最近动作</small><strong>{displayAction(life?.last_action)}</strong></div>
            </div>
          </div>
          <div className="panel brain-panel">
            <div className="panel-head"><span><Brain size={15}/> 03 / 认知核心</span></div>
            <div className="core-visual"><div className="core-ring"><Cpu size={30}/></div><span>AI 运行时</span></div>
            <p>感知、情景记忆与多智能体认知已具备基础 API。已审批计划可由主人手动启动，并按步骤请求 MHR 视口执行；动作必须绑定经过人工语义审查的片段，客户端结果仍未独立验证。自主模式保持关闭。</p>
            {life && <CognitionPanel entityId={life.entity_id} apiFetch={apiFetch} onPlansChanged={async () => {
              const response = await apiFetch("/api/v1/life/" + life.entity_id + "/plans");
              if (response.ok) setPlans(await response.json() as PlanItem[]);
            }} />}
            {life && <BodyActionExperienceReviewPanel entityId={life.entity_id} apiFetch={apiFetch} />}
          </div>
        </aside>
      </section>

      {life && <SensorCapturePanel entityId={life.entity_id} apiFetch={apiFetch} />}

      {life && skeletonSyncKey && simulationObjectId && <LivePoseCapturePanel entityId={life.entity_id} simulationId={skeletonSyncKey} objectId={simulationObjectId} apiFetch={apiFetch} onPoseEstimate={setMultiViewPoseEstimate} />}
      {life && <MhrLandmarkRetargetReviewPanel estimate={multiViewPoseEstimate} neutralMhrSkeleton={mhrRestSkeletonRef.current} poseParameters={mhrPoseParameters} />}

      {life && <SimulationWorldPanel entityId={life.entity_id} apiFetch={apiFetch} />}
      {life && <MuscleControlPanel entityId={life.entity_id} simulationId={skeletonSyncKey} rigId={mhrRigId} apiFetch={apiFetch} />}

      <section className="lower-grid">
        <div className="panel controls">
          <div className="panel-head"><span><Radio size={15}/> 04 / 指令控制台</span></div>
          {!life ? <button className="primary wide" disabled={busy} onClick={createLife}><Play size={15}/> {busy ? "正在初始化..." : "创建数字生命实例"}</button> : <>
            {!skeletonSyncKey && <button className="secondary wide" disabled={busy} onClick={() => { setBusy(true); void initializeSandboxForLife(life.entity_id).catch(error => setMessage(error instanceof Error ? error.message : "仿真初始化失败")).finally(() => setBusy(false)); }}>初始化仿真环境并连接人体</button>}
            <div className="action-grid">{actions.map(action => <button key={action} disabled={busy || ["PAUSED","STOPPED"].includes(life.status)} onClick={() => command(action)}>{actionLabels[action] ?? action}</button>)}</div>
            <div className="safety-actions">
              {life.status === "PAUSED" && <button onClick={() => command("RESUME")} disabled={busy}><Play size={14}/> 恢复运行</button>}
              <button onClick={() => command("PAUSE")} disabled={busy || life.status === "STOPPED" || life.status === "PAUSED"}><Pause size={14}/> 暂停</button>
              <button className="stop" onClick={() => command("STOP")} disabled={busy}><CircleStop size={14}/> 紧急停止</button>
              <button onClick={resetLife} disabled={busy}><RotateCcw size={14}/> 重置</button>
            </div>
          </>}
          <VoiceCommandPanel disabled={busy || !life} onCommand={command} />
          <div className="console-message"><Waves size={14}/>{message}</div>
        </div>
        <div className="panel roadmap">
          <div className="panel-head"><span><RotateCcw size={15}/> 05 / 开发进度</span></div>
          <ol>
            <li className="done"><b>01</b><span>仓库与系统基础</span><small>进行中</small></li>
            <li><b>02</b><span>真实 3D 人体与动作</span><small>进行中</small></li>
            <li><b>03</b><span>AI 大脑与长期记忆</span><small>计划中</small></li>
            <li><b>04</b><span>地球环境与物理交互</span><small>计划中</small></li>
            <li><b>05</b><span>感知、学习与自主生活</span><small>计划中</small></li>
          </ol>
          <div className="plan-console">
            <div className="panel-head"><span>06 / 所有者已审批计划</span><span className="live-tag">{plans.filter(plan => plan.status === "approved").length} 待执行</span></div>
            {activePlanExecution && <p className="console-message">正在执行：{displayAction(activePlanExecution.action)} · 版本 {activePlanExecution.revision}</p>}
            {plans.filter(plan => plan.status === "approved").length === 0
              ? <p>暂无已审批计划。认知提案需要先经过主人审核并生成计划。</p>
              : plans.filter(plan => plan.status === "approved").map(plan => (
                <div className="plan-item" key={plan.plan_id}>
                  <strong>{plan.title}</strong>
                  <small>{plan.steps.length} 个步骤 · {plan.steps.map(step => displayAction(step.action)).join(" → ")}</small>
                  <button className="secondary wide" disabled={busy || Boolean(activePlanExecution) || life?.status === "PAUSED" || life?.status === "STOPPED"} onClick={() => void startPlanExecution(plan)}>
                    {busy ? "正在检查..." : "主人确认并启动模拟计划"}
                  </button>
                </div>
              ))}
            <small>仅执行已审批计划；每次只请求一个步骤。MHR 客户端结果属于未独立验证的运行时报告。</small>
          </div>
        </div>
      </section>
      <footer><span>MY DIGITAL LIFE © 2026</span><span>安全模拟 · 人类掌控 · 持续演进</span></footer>
    </main>
  );
}
