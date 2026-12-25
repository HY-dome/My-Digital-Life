import { useEffect, useRef, useState } from "react";
import { Camera, Mic, Square, X } from "lucide-react";

type CaptureKind = "image" | "audio";
type CaptureRecord = {
  kind: CaptureKind;
  url: string;
  mimeType: string;
  size: number;
  capturedAt: string;
};

const MAX_AUDIO_MS = 10_000;
const MAX_IMAGE_BYTES = 8 * 1024 * 1024;
const MAX_AUDIO_BYTES = 5 * 1024 * 1024;

function stopStream(stream: MediaStream | null) {
  stream?.getTracks().forEach(track => track.stop());
}

function chooseAudioMimeType() {
  if (typeof MediaRecorder === "undefined") return "";
  return ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"]
    .find(type => MediaRecorder.isTypeSupported(type)) ?? "";
}

export default function SensorCapturePanel() {
  const [mode, setMode] = useState<"idle" | "camera" | "recording">("idle");
  const [status, setStatus] = useState("传感器待命 · 不会自动开启摄像头或麦克风");
  const [capture, setCapture] = useState<CaptureRecord | null>(null);
  const [busy, setBusy] = useState(false);
  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const timerRef = useRef<number | null>(null);
  const captureUrlRef = useRef<string | null>(null);

  function clearCapture() {
    if (captureUrlRef.current) URL.revokeObjectURL(captureUrlRef.current);
    captureUrlRef.current = null;
    setCapture(null);
  }

  function stopCamera() {
    stopStream(streamRef.current);
    streamRef.current = null;
    if (videoRef.current) videoRef.current.srcObject = null;
    setMode("idle");
  }

  function stopRecording() {
    if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    timerRef.current = null;
    const recorder = recorderRef.current;
    if (recorder && recorder.state !== "inactive") recorder.stop();
    else {
      stopStream(streamRef.current);
      streamRef.current = null;
      setMode("idle");
    }
  }

  useEffect(() => () => {
    if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    if (recorderRef.current && recorderRef.current.state !== "inactive") {\n      recorderRef.current.onstop = null;\n      recorderRef.current.onerror = null;\n      recorderRef.current.stop();\n    }
    stopStream(streamRef.current);
    if (captureUrlRef.current) URL.revokeObjectURL(captureUrlRef.current);
  }, []);

  async function startCamera() {
    if (!navigator.mediaDevices?.getUserMedia) {
      setStatus("当前环境不支持摄像头采集；请使用 HTTPS 或 localhost。");
      return;
    }
    setBusy(true);
    clearCapture();
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: false,
        video: { facingMode: "user", width: { ideal: 1280 }, height: { ideal: 720 } }
      });
      streamRef.current = stream;
      setMode("camera");
      if (videoRef.current) {
        videoRef.current.srcObject = stream;
        await videoRef.current.play();
      }
      setStatus("摄像头已由你主动开启 · 仅本地预览，未上传");
    } catch (error) {
      stopStream(streamRef.current);
      streamRef.current = null;
      setMode("idle");
      setStatus(error instanceof Error && error.name === "NotAllowedError"
        ? "摄像头权限被拒绝。"
        : "无法启动摄像头；请检查设备权限和 HTTPS 环境。");
    } finally {
      setBusy(false);
    }
  }

  async function takePhoto() {
    const video = videoRef.current;
    if (!video || video.readyState < HTMLMediaElement.HAVE_CURRENT_DATA) {
      setStatus("摄像头画面尚未就绪。");
      return;
    }
    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    if (!canvas.width || !canvas.height) {
      setStatus("摄像头未提供有效画面。");
      return;
    }
    const blob = await new Promise<Blob | null>(resolve => canvas.toBlob(resolve, "image/jpeg", 0.86));
    if (!blob || blob.size > MAX_IMAGE_BYTES) {
      setStatus("图像生成失败或超过 8 MB 限制。");
      return;
    }
    clearCapture();
    const url = URL.createObjectURL(blob);
    captureUrlRef.current = url;
    setCapture({ kind: "image", url, mimeType: blob.type, size: blob.size, capturedAt: new Date().toISOString() });
    setStatus("单帧图像已捕获 · 仅保存在当前页面内存中，未上传或分析");
    stopCamera();
  }

  async function startRecording() {
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      setStatus("当前浏览器不支持音频采集或录制。");
      return;
    }
    const mimeType = chooseAudioMimeType();
    if (!mimeType) {
      setStatus("浏览器没有可用的受支持音频编码格式。");
      return;
    }
    setBusy(true);
    clearCapture();
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: false });
      streamRef.current = stream;
      chunksRef.current = [];
      const recorder = new MediaRecorder(stream, { mimeType });
      recorderRef.current = recorder;
      recorder.ondataavailable = event => {
        if (event.data.size) chunksRef.current.push(event.data);
      };
      recorder.onerror = () => setStatus("音频录制发生错误。");
      recorder.onstop = () => {
        const blob = new Blob(chunksRef.current, { type: recorder.mimeType });
        chunksRef.current = [];
        stopStream(streamRef.current);
        streamRef.current = null;
        recorderRef.current = null;
        setMode("idle");
        if (!blob.size || blob.size > MAX_AUDIO_BYTES) {
          setStatus("音频为空或超过 5 MB 限制，已丢弃。");
          return;
        }
        const url = URL.createObjectURL(blob);
        captureUrlRef.current = url;
        setCapture({ kind: "audio", url, mimeType: blob.type, size: blob.size, capturedAt: new Date().toISOString() });
        setStatus("短音频片段已录制 · 仅保存在当前页面内存中，未上传或分析");
      };
      recorder.start(250);
      setMode("recording");
      setStatus("正在录音 · 最长 10 秒 · 点击停止可提前结束");
      timerRef.current = window.setTimeout(stopRecording, MAX_AUDIO_MS);
    } catch (error) {
      stopStream(streamRef.current);
      streamRef.current = null;
      setMode("idle");
      setStatus(error instanceof Error && error.name === "NotAllowedError"
        ? "麦克风权限被拒绝。"
        : "无法启动麦克风；请检查设备权限和 HTTPS 环境。");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="sensor-capture panel" aria-label="主动传感器采集">
      <div className="panel-head"><span><Camera size={15}/> 06 / SENSOR INPUT</span><span className="live-tag">USER CONTROLLED</span></div>
      <p className="sensor-disclaimer">只有点击启动后才会请求设备权限。不会后台录制；采集内容仅用于本地预览，目前没有上传或 AI 分析接口。</p>
      <div className="sensor-actions">
        <button type="button" disabled={busy || mode !== "idle"} onClick={startCamera}><Camera size={14}/> 开启摄像头</button>
        <button type="button" disabled={busy || mode !== "idle"} onClick={startRecording}><Mic size={14}/> 录制短音频</button>
        {mode === "camera" && <button type="button" onClick={takePhoto}><Camera size={14}/> 捕获单帧</button>}\n        {mode === "recording" && <button type="button" className="sensor-stop" onClick={stopRecording}><Square size={13}/> 停止录音</button>}
        {mode === "camera" && <button type="button" className="sensor-stop" onClick={() => { stopCamera(); setStatus("摄像头已停止"); }}><X size={13}/> 关闭摄像头</button>}
      </div>
      <video ref={videoRef} className={mode === "camera" ? "sensor-video visible" : "sensor-video"} muted playsInline aria-label="本地摄像头预览" />
      {capture && <div className="sensor-result">
        {capture.kind === "image" ? <img src={capture.url} alt="本地捕获的单帧图像"/> : <audio src={capture.url} controls />}
        <div><small>{capture.kind.toUpperCase()} · {capture.mimeType} · {(capture.size / 1024).toFixed(1)} KB</small><small>{capture.capturedAt}</small></div>
        <button type="button" onClick={clearCapture}>清除本地采集</button>
      </div>}
      <p className={mode === "recording" ? "sensor-status recording" : "sensor-status"} role="status">{status}</p>
    </section>
  );
}
