import { useEffect, useRef, useState } from "react";
import { Activity, Camera, CircleStop, LoaderCircle } from "lucide-react";
import { summarizePoseLandmarks, type PoseLandmark, type PoseLandmarkSummary } from "./pose-landmark";
import { createPoseObservationId, createPoseObservationPayload } from "./pose-observation";

export type PoseSkeletonEstimate = {
  status: "estimated_unverified" | "not_ready";
  reason?: string;
  capture_slot_ms?: number | null;
  landmark_count?: number;
  requested_landmark_count?: number;
  minimum_landmarks_required?: number;
  landmarks?: Record<string, {
    position_m: { x:number; y:number; z:number };
    camera_count:number;
    source_ids:string[];
    mean_reprojection_error_px:number;
    max_reprojection_error_px:number;
    max_parallax_angle_deg:number;
  }>;
  rejected_landmarks?: Record<string,string>;
  world_state_updated?: boolean;
  physical_calibration_verified?: boolean;
};
const POSE_LANDMARK_LABELS:Record<string,string>={
  nose:"鼻尖",left_shoulder:"左肩",right_shoulder:"右肩",
  left_elbow:"左肘",right_elbow:"右肘",left_wrist:"左腕",right_wrist:"右腕",
  left_hip:"左髋",right_hip:"右髋",left_knee:"左膝",right_knee:"右膝",
  left_ankle:"左踝",right_ankle:"右踝"
};

type PoseResult = { landmarks?: PoseLandmark[][] };
type VideoFrameMetadata = { mediaTime:number; expectedDisplayTime:number; captureTime?:number };
type VideoFrameElement = HTMLVideoElement & { requestVideoFrameCallback?: (callback:(now:number,metadata:VideoFrameMetadata)=>void)=>number; cancelVideoFrameCallback?: (handle:number)=>void };
type PoseLandmarkerHandle = {
  detectForVideo: (video: HTMLVideoElement, timestampMs: number) => PoseResult;
  close: () => void;
};
type MediaPipeModule = {
  FilesetResolver: { forVisionTasks: (path: string) => Promise<unknown> };
  PoseLandmarker: {
    createFromOptions: (vision: unknown, options: Record<string, unknown>) => Promise<PoseLandmarkerHandle>;
    POSE_CONNECTIONS: Array<{ start: number; end: number }>;
  };
};

const MODULE_URL = import.meta.env.VITE_MEDIAPIPE_MODULE_URL
  || "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@1.5.0/vision_bundle.mjs";
const WASM_URL = import.meta.env.VITE_MEDIAPIPE_WASM_BASE
  || "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@1.5.0/wasm";
const MODEL_URL = import.meta.env.VITE_MEDIAPIPE_POSE_MODEL_URL
  || "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task";

function stopMediaStream(stream: MediaStream | null) {
  stream?.getTracks().forEach(track => track.stop());
}

type Props = {entityId:string;simulationId:string;objectId:string;apiFetch:(input:RequestInfo|URL,init?:RequestInit)=>Promise<Response>;onPoseEstimate?:(estimate:PoseSkeletonEstimate)=>void};
export default function LivePoseCapturePanel({entityId,simulationId,objectId,apiFetch,onPoseEstimate}:Props) {
  const [running, setRunning] = useState(false);
  const [loading, setLoading] = useState(false);
  const [status, setStatus] = useState("实时人体姿态识别待命 · 不会自动开启摄像头");
  const [keypoints, setKeypoints] = useState<PoseLandmarkSummary[]>([]);
  const [frameCount, setFrameCount] = useState(0);
  const [persistedCount,setPersistedCount]=useState(0);
  const [backendStatus,setBackendStatus]=useState("等待仿真相机连接");
  const [multiViewPose,setMultiViewPose]=useState<PoseSkeletonEstimate|null>(null);
  const [multiViewBusy,setMultiViewBusy]=useState(false);
  const [multiViewStatus,setMultiViewStatus]=useState("尚未请求多摄像头三维姿态");
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const landmarkerRef = useRef<PoseLandmarkerHandle | null>(null);
  const connectionsRef = useRef<Array<{ start: number; end: number }>>([]);
  const animationRef = useRef<number | null>(null);
  const videoFrameCallbackRef = useRef<number | null>(null);
  const lastVideoTimeRef = useRef(-1);
  const lastUiUpdateRef = useRef(0);
  const frameCountRef = useRef(0);
  const runningRef = useRef(false);
  const apiFetchRef=useRef(apiFetch); apiFetchRef.current=apiFetch;
  const sourceIdRef=useRef("browser-camera-"+crypto.randomUUID());
  const clockSyncRef=useRef<{syncId:string;offsetMs:number}|null>(null);
  const observationInFlightRef=useRef(false),lastObservationBucketRef=useRef(-1),frameSequenceRef=useRef(0);

  function stopCapture(message = "实时人体识别已停止") {
    runningRef.current = false;
    if (animationRef.current !== null) cancelAnimationFrame(animationRef.current);
    animationRef.current = null;
    if(videoFrameCallbackRef.current!==null){(videoRef.current as VideoFrameElement|null)?.cancelVideoFrameCallback?.(videoFrameCallbackRef.current);videoFrameCallbackRef.current=null;}
    stopMediaStream(streamRef.current);
    streamRef.current = null;
    if (videoRef.current) videoRef.current.srcObject = null;
    const context = canvasRef.current?.getContext("2d");
    if (context && canvasRef.current) context.clearRect(0, 0, canvasRef.current.width, canvasRef.current.height);
    setRunning(false);
    setKeypoints([]);
    setStatus(message);
  }

  useEffect(() => () => {
    runningRef.current = false;
    if (animationRef.current !== null) cancelAnimationFrame(animationRef.current);
    if(videoFrameCallbackRef.current!==null){(videoRef.current as VideoFrameElement|null)?.cancelVideoFrameCallback?.(videoFrameCallbackRef.current);videoFrameCallbackRef.current=null;}
    stopMediaStream(streamRef.current);
    streamRef.current = null;
    landmarkerRef.current?.close();
    landmarkerRef.current = null;
  }, []);

  useEffect(()=>{
    if(!running)return;
    let active=true,busy=false,lastSyncAt=0;
    const endpoint=`/api/v1/life/${encodeURIComponent(entityId)}/simulations/${encodeURIComponent(simulationId)}`;
    const syncClock=async()=>{
      const clientSentAt=new Date().toISOString();
      const beginResponse=await apiFetchRef.current(endpoint+"/cameras/clock-sync/begin",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({source_id:sourceIdRef.current})});
      const clientReceivedAt=new Date().toISOString(),begin=await beginResponse.json().catch(()=>({}));
      if(!beginResponse.ok)throw new Error(begin.detail??"相机时钟同步初始化失败");
      const completeResponse=await apiFetchRef.current(endpoint+"/cameras/clock-sync/complete",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({source_id:sourceIdRef.current,sync_id:begin.sync_id,client_sent_at:clientSentAt,client_received_at:clientReceivedAt})});
      const complete=await completeResponse.json().catch(()=>({}));
      if(!completeResponse.ok)throw new Error(complete.detail??"相机时钟同步失败");
      if(!active)return;
      clockSyncRef.current={syncId:complete.sync_id,offsetMs:complete.clock_offset_ms};lastSyncAt=Date.now();
      if(active)setBackendStatus(`相机已登记 · 时钟已同步 · 往返延迟 ${Number(complete.round_trip_ms).toFixed(1)} ms`);
    };
    const tick=async()=>{
      if(!active||busy)return;busy=true;
      try{
        const response=await apiFetchRef.current(endpoint+"/cameras/heartbeat",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({source_id:sourceIdRef.current})});
        const data=await response.json().catch(()=>({}));if(!response.ok)throw new Error(data.detail??"相机心跳登记失败");
        if(!lastSyncAt||Date.now()-lastSyncAt>=30000)await syncClock();else if(active)setBackendStatus("相机在线 · 时钟同步有效");
      }catch(error){if(active)setBackendStatus(error instanceof Error?"后端相机连接异常："+error.message:"后端相机连接异常");}
      finally{busy=false;}
    };
    setBackendStatus("正在登记相机来源并同步服务端时钟…");void tick();
    const timer=window.setInterval(()=>void tick(),5000);
    return()=>{active=false;window.clearInterval(timer);clockSyncRef.current=null;};
  },[running,entityId,simulationId]);

  async function persistPoseObservation(landmarks:PoseLandmark[],imageWidth:number,imageHeight:number,frameTimestampMs:number,timestampBasis:string){
    const clock=clockSyncRef.current;if(!clock||observationInFlightRef.current)return;
    observationInFlightRef.current=true;const sequence=++frameSequenceRef.current;
    const sourceClockObservedAt=new Date(frameTimestampMs).toISOString();
    const observedAt=new Date(frameTimestampMs+clock.offsetMs).toISOString();
    try{
      const payload=createPoseObservationPayload({sourceId:sourceIdRef.current,frameSequence:sequence,clockSyncId:clock.syncId,observedAt,sourceClockObservedAt,timestampBasis,imageWidth,imageHeight,landmarks});
      const response=await apiFetchRef.current(`/api/v1/life/${encodeURIComponent(entityId)}/simulations/${encodeURIComponent(simulationId)}/observations`,{
        method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({observation_type:"visual",subject_object_id:objectId,external_observation_id:createPoseObservationId(sourceIdRef.current,sequence),observed_at:observedAt,payload}),
      });
      const result=await response.json().catch(()=>({}));if(!response.ok)throw new Error(result.detail??`HTTP ${response.status}`);
      setPersistedCount(v=>v+(result.duplicate?0:1));
      setBackendStatus(result.duplicate?"重复帧已幂等去重":"姿态观测已写入仿真记录 · 尚未驱动 3D 骨架");
    }catch(error){setBackendStatus(error instanceof Error?"姿态观测未写入："+error.message:"姿态观测未写入");}
    finally{observationInFlightRef.current=false;}
  }

  async function loadLandmarker(): Promise<PoseLandmarkerHandle> {
    if (landmarkerRef.current) return landmarkerRef.current;
    setStatus("正在加载人体姿态模型与 WebAssembly 运行时…");
    const moduleUrl = MODULE_URL;
    const mediaPipe = await import(/* @vite-ignore */ moduleUrl) as unknown as MediaPipeModule;
    const vision = await mediaPipe.FilesetResolver.forVisionTasks(WASM_URL);
    const options = {
      runningMode: "VIDEO",
      numPoses: 1,
      minPoseDetectionConfidence: 0.6,
      minPosePresenceConfidence: 0.6,
      minTrackingConfidence: 0.6,
      outputSegmentationMasks: false,
    };
    let landmarker: PoseLandmarkerHandle;
    try {
      landmarker = await mediaPipe.PoseLandmarker.createFromOptions(vision, {
        ...options, baseOptions: { modelAssetPath: MODEL_URL, delegate: "GPU" },
      });
    } catch {
      setStatus("GPU 姿态推理不可用，正在切换 CPU 模式…");
      landmarker = await mediaPipe.PoseLandmarker.createFromOptions(vision, {
        ...options, baseOptions: { modelAssetPath: MODEL_URL, delegate: "CPU" },
      });
    }
    landmarkerRef.current = landmarker;
    connectionsRef.current = mediaPipe.PoseLandmarker.POSE_CONNECTIONS;
    return landmarker;
  }

  function drawPose(landmarks: PoseLandmark[]) {
    const video = videoRef.current;
    const canvas = canvasRef.current;
    if (!video || !canvas || !video.videoWidth || !video.videoHeight) return;
    if (canvas.width !== video.videoWidth || canvas.height !== video.videoHeight) {
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
    }
    const context = canvas.getContext("2d");
    if (!context) return;
    context.clearRect(0, 0, canvas.width, canvas.height);
    const pointIsVisible = (index: number) => {
      const point = landmarks[index];
      return !!point && Number.isFinite(point.x) && Number.isFinite(point.y)
        && (point.visibility === undefined || point.visibility >= 0.35);
    };
    context.lineWidth = Math.max(2, canvas.width / 500);
    context.strokeStyle = "rgba(70, 235, 220, 0.92)";
    for (const edge of connectionsRef.current) {
      if (!pointIsVisible(edge.start) || !pointIsVisible(edge.end)) continue;
      const from = landmarks[edge.start];
      const to = landmarks[edge.end];
      context.beginPath();
      context.moveTo(from.x * canvas.width, from.y * canvas.height);
      context.lineTo(to.x * canvas.width, to.y * canvas.height);
      context.stroke();
    }
    context.fillStyle = "rgba(255, 215, 120, 0.98)";
    for (let index = 0; index < landmarks.length; index++) {
      if (!pointIsVisible(index)) continue;
      const point = landmarks[index];
      context.beginPath();
      context.arc(point.x * canvas.width, point.y * canvas.height, Math.max(2, canvas.width / 260), 0, Math.PI * 2);
      context.fill();
    }
  }

  function runFrameLoop() {
    const video=videoRef.current as VideoFrameElement|null;
    if(!video)return;
    const schedule=()=>{
      if(!runningRef.current)return;
      if(typeof video.requestVideoFrameCallback==="function"){
        videoFrameCallbackRef.current=video.requestVideoFrameCallback((callbackNow,metadata)=>processFrame(callbackNow,metadata));
      }else{
        animationRef.current=requestAnimationFrame(now=>processFrame(now));
      }
    };
    const processFrame=(callbackNow:number,metadata?:VideoFrameMetadata)=>{
      if(!runningRef.current)return;
      try{
        if(video.readyState>=HTMLMediaElement.HAVE_CURRENT_DATA&&video.currentTime!==lastVideoTimeRef.current){
          lastVideoTimeRef.current=video.currentTime;
          const landmarker=landmarkerRef.current;
          if(landmarker){
            const result=landmarker.detectForVideo(video,metadata?.mediaTime!==undefined?metadata.mediaTime*1000:callbackNow);
            const landmarks=result.landmarks?.[0];
            if(landmarks){
              drawPose(landmarks);frameCountRef.current+=1;
              const clock=clockSyncRef.current;
              if(clock){
                const frameTime=Number.isFinite(metadata?.captureTime)?metadata!.captureTime!:
                  Number.isFinite(metadata?.expectedDisplayTime)?metadata!.expectedDisplayTime:callbackNow;
                const timestampBasis=Number.isFinite(metadata?.captureTime)?"video_frame_capture_time":
                  Number.isFinite(metadata?.expectedDisplayTime)?"video_frame_presentation_time_estimate":"frame_callback_processing_time_estimate";
                const frameTimestampMs=performance.timeOrigin+frameTime;
                const bucket=Math.floor((frameTimestampMs+clock.offsetMs)/500);
                if(bucket>lastObservationBucketRef.current){
                  lastObservationBucketRef.current=bucket;
                  void persistPoseObservation(landmarks,video.videoWidth,video.videoHeight,frameTimestampMs,timestampBasis);
                }
              }
              const now=performance.now();
              if(now-lastUiUpdateRef.current>=200){
                setKeypoints(summarizePoseLandmarks(landmarks,video.videoWidth,video.videoHeight));
                setFrameCount(frameCountRef.current);lastUiUpdateRef.current=now;
              }
            }else{
              const context=canvasRef.current?.getContext("2d");
              if(context&&canvasRef.current)context.clearRect(0,0,canvasRef.current.width,canvasRef.current.height);
              const now=performance.now();
              if(now-lastUiUpdateRef.current>=500){setKeypoints([]);lastUiUpdateRef.current=now;}
            }
          }
        }
      }catch(error){
        stopCapture(error instanceof Error?"姿态识别停止："+error.message:"姿态识别发生错误");return;
      }
      schedule();
    };
    schedule();
  }

  async function startCapture() {
    if (!navigator.mediaDevices?.getUserMedia) {
      setStatus("当前浏览器不支持摄像头采集；请使用 HTTPS 或本机地址。");
      return;
    }
    setLoading(true);
    try {
      await loadLandmarker();
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: false,
        video: { facingMode: "user", width: { ideal: 1280 }, height: { ideal: 720 } },
      });
      streamRef.current = stream;
      const video = videoRef.current;
      if (!video) throw new Error("摄像头预览节点尚未就绪");
      video.srcObject = stream;
      await video.play();
      lastVideoTimeRef.current = -1;
      lastUiUpdateRef.current = 0;
      frameCountRef.current = 0;
      lastObservationBucketRef.current=-1;setPersistedCount(0);
      runningRef.current = true;
      setRunning(true);
      setStatus("人体关键点识别运行中 · 视频帧仅在当前浏览器本地推理，不会由此面板上传");
      runFrameLoop();
    } catch (error) {
      stopMediaStream(streamRef.current);
      streamRef.current = null;
      if (videoRef.current) videoRef.current.srcObject = null;
      setRunning(false);
      setStatus(error instanceof Error && error.name === "NotAllowedError"
        ? "摄像头权限被拒绝。"
        : error instanceof Error ? "无法启动实时识别：" + error.message : "无法启动实时识别");
    } finally {
      setLoading(false);
    }
  }

  async function requestMultiViewPose(){
    if(multiViewBusy)return;
    setMultiViewBusy(true);setMultiViewStatus("正在匹配多路相机的同时间槽关键点…");
    try{
      const path="/api/v1/life/"+encodeURIComponent(entityId)+"/simulations/"+encodeURIComponent(simulationId)+"/cameras/pose-skeleton/latest";
      const response=await apiFetchRef.current(path,{method:"GET",headers:{Accept:"application/json"}});
      const result=await response.json().catch(()=>({}));
      if(!response.ok)throw new Error(result.detail??("HTTP "+response.status));
      setMultiViewPose(result as PoseSkeletonEstimate);
      onPoseEstimate?.(result as PoseSkeletonEstimate);
      if(result.status==="estimated_unverified"){
        setMultiViewStatus("已生成未认证三维估计 · "+result.landmark_count+"/"+result.requested_landmark_count+" 个关键点 · 不会自动驱动 MHR");
      }else{
        setMultiViewStatus("尚未达到三维重建条件 · "+(result.reason??"需要更多同步相机证据"));
      }
    }catch(error){
      setMultiViewPose(null);
      onPoseEstimate?.({status:"not_ready",reason:error instanceof Error?error.message:"三维姿态请求失败"});
      setMultiViewStatus(error instanceof Error?"三维姿态请求失败："+error.message:"三维姿态请求失败");
    }finally{setMultiViewBusy(false);}
  }

  const visibleCount = keypoints.filter(point => point.visible).length;
  return (
    <section className="live-pose-capture panel" aria-label="实时人体姿态识别">
      <div className="panel-head"><span><Activity size={15}/> 07 / 实时人体姿态识别</span><span className="live-tag">{running ? "本地推理中" : "用户主动控制"}</span></div>
      <p className="sensor-disclaimer">只有点击开启后才会申请摄像头权限。MediaPipe 在浏览器端执行单人 33 点人体姿态检测；视频帧不上传。本面板每秒最多约 2 次向仿真 API 发送 13 个重点关键点的二维坐标、可见度和时间同步元数据，用于保存视觉观察记录；不会自动修改世界对象位置，也不会直接驱动 MHR 骨架。模型和 WASM 运行时从配置的资源地址加载，首次使用需要网络或自行部署这些资源。MediaPipe 隐私说明还提及性能/使用统计，请在部署前查看对应 SDK 版本的隐私条款。</p>
      <div className="sensor-actions">
        {!running
          ? <button type="button" disabled={loading} onClick={startCapture}>{loading ? <LoaderCircle size={14} className="spin"/> : <Camera size={14}/>} {loading ? "正在启动…" : "开启实时人体识别"}</button>
          : <button type="button" className="sensor-stop" onClick={() => stopCapture()}><CircleStop size={14}/> 停止识别</button>}
        <button type="button" disabled={multiViewBusy} onClick={() => void requestMultiViewPose()}>
          {multiViewBusy ? <LoaderCircle size={14} className="spin"/> : <Activity size={14}/>}
          {multiViewBusy ? "正在重建…" : "请求多摄像头三维姿态"}
        </button>
      </div>
      <div className={running ? "live-pose-stage visible" : "live-pose-stage"}>
        <video ref={videoRef} className="live-pose-video" muted playsInline aria-label="实时人体视频预览"/>
        <canvas ref={canvasRef} className="live-pose-overlay" aria-label="人体关键点骨架覆盖层"/>
      </div>
      <div className="live-pose-metrics">
        <span>已处理帧数 <strong>{frameCount}</strong></span>
        <span>关键点 <strong>{keypoints.length}/13</strong></span>
        <span>有效关键点 <strong>{visibleCount}</strong></span>
        <span>已写入观测 <strong>{persistedCount}</strong></span>
      </div>
      {keypoints.length > 0 && <div className="live-pose-keypoints">
        {keypoints.map(point => <div key={point.key} className={point.visible ? "live-pose-point" : "live-pose-point dim"}>
          <strong>{point.label}</strong>
          <small>{point.xPx.toFixed(1)}, {point.yPx.toFixed(1)} px</small>
          <small>{point.visibility === null ? "置信度未提供" : "可见度 " + point.visibility.toFixed(2)}</small>
        </div>)}
      </div>}
      <p className="sensor-status" role="status">{status}</p>
      <p className="sensor-status" role="status">{backendStatus}</p>
      <div className="live-pose-metrics" aria-live="polite">
        <span>三维估计状态 <strong>{multiViewPose?.status==="estimated_unverified"?"未认证估计":multiViewPose?.status==="not_ready"?"证据不足":"未请求"}</strong></span>
        <span>三维关键点 <strong>{multiViewPose?.landmark_count??0}/{multiViewPose?.requested_landmark_count??13}</strong></span>
        <span>同一时间槽 <strong>{multiViewPose?.capture_slot_ms??"—"}</strong></span>
      </div>
      {multiViewPose?.landmarks && <div className="live-pose-keypoints" aria-label="多摄像头三维关键点估计">
        {Object.entries(multiViewPose.landmarks).map(([key,point])=><div key={key} className="live-pose-point">
          <strong>{POSE_LANDMARK_LABELS[key]??key}</strong>
          <small>{point.position_m.x.toFixed(3)}, {point.position_m.y.toFixed(3)}, {point.position_m.z.toFixed(3)} m</small>
          <small>{point.camera_count} 路相机 · 重投影误差 {point.max_reprojection_error_px.toFixed(2)} px</small>
        </div>)}
      </div>}
      <p className="sensor-status" role="status">{multiViewStatus}</p>
      <p className="sensor-status">三维结果仍是未认证几何估计，不等同医学标定或 MHR 127 关节姿态。</p>

    </section>
  );
}
