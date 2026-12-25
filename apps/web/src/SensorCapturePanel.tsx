import { useEffect, useRef, useState } from "react";
import { Camera, Mic, Square, X } from "lucide-react";

type CaptureKind = "image" | "audio";
type CaptureRecord = {
  kind: CaptureKind;
  blob: Blob;
  url: string;
  mimeType: string;
  size: number;
  capturedAt: string;
};

const MAX_AUDIO_MS = 10_000;
const MAX_IMAGE_BYTES = 8 * 1024 * 1024;
const MAX_AUDIO_BYTES = 5 * 1024 * 1024;


async function encodePcmWav16kMono(source: Blob): Promise<Blob> {
  const context = new AudioContext();
  try {
    const decoded = await context.decodeAudioData(await source.arrayBuffer());
    const channels = Array.from({ length: decoded.numberOfChannels }, (_, channel) => decoded.getChannelData(channel));
    const outputLength = Math.max(1, Math.floor(decoded.length * 16000 / decoded.sampleRate));
    const pcm = new Int16Array(outputLength);
    for (let i = 0; i < outputLength; i++) {
      const position = i * decoded.sampleRate / 16000;
      const left = Math.floor(position);
      const fraction = position - left;
      let mixed = 0;
      for (const channel of channels) {
        const a = channel[Math.min(left, channel.length - 1)] ?? 0;
        const b = channel[Math.min(left + 1, channel.length - 1)] ?? a;
        mixed += a + (b - a) * fraction;
      }
      const sample = Math.max(-1, Math.min(1, mixed / channels.length));
      pcm[i] = sample < 0 ? Math.round(sample * 32768) : Math.round(sample * 32767);
    }
    const buffer = new ArrayBuffer(44 + pcm.byteLength);
    const view = new DataView(buffer);
    const write = (offset: number, value: string) => {
      for (let i = 0; i < value.length; i++) view.setUint8(offset + i, value.charCodeAt(i));
    };
    write(0, "RIFF"); view.setUint32(4, 36 + pcm.byteLength, true); write(8, "WAVE");
    write(12, "fmt "); view.setUint32(16, 16, true); view.setUint16(20, 1, true);
    view.setUint16(22, 1, true); view.setUint32(24, 16000, true); view.setUint32(28, 32000, true);
    view.setUint16(32, 2, true); view.setUint16(34, 16, true); write(36, "data");
    view.setUint32(40, pcm.byteLength, true);
    new Int16Array(buffer, 44).set(pcm);
    return new Blob([buffer], { type: "audio/wav" });
  } finally {
    await context.close();
  }
}

function stopStream(stream: MediaStream | null) {
  stream?.getTracks().forEach(track => track.stop());
}

function chooseAudioMimeType() {
  if (typeof MediaRecorder === "undefined") return "";
  return ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"]
    .find(type => MediaRecorder.isTypeSupported(type)) ?? "";
}

export default function SensorCapturePanel({ entityId, apiFetch }: { entityId: string; apiFetch: (input: RequestInfo | URL, init?: RequestInit) => Promise<Response> }) {
  const [mode, setMode] = useState<"idle" | "camera" | "recording">("idle");
  const [status, setStatus] = useState("传感器待命 · 不会自动开启摄像头或麦克风");
  const [capture, setCapture] = useState<CaptureRecord | null>(null);
  const [busy, setBusy] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [perceiving, setPerceiving] = useState(false);
  const [uploadedMediaRef, setUploadedMediaRef] = useState<string | null>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const timerRef = useRef<number | null>(null);
  const captureUrlRef = useRef<string | null>(null);
  const recordingStartedAtRef = useRef<string | null>(null);

  function clearCapture() {
    if (uploadedMediaRef) {
      void apiFetch(`/api/v1/life/${encodeURIComponent(entityId)}/media/${encodeURIComponent(uploadedMediaRef)}`, { method: "DELETE" }).catch(() => undefined);
      setUploadedMediaRef(null);
    }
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
    if (recorderRef.current && recorderRef.current.state !== "inactive") {
      recorderRef.current.onstop = null;
      recorderRef.current.onerror = null;
      recorderRef.current.stop();
    }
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
    setCapture({ kind: "image", blob, url, mimeType: blob.type, size: blob.size, capturedAt: new Date().toISOString() });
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
          recordingStartedAtRef.current = null;
          setStatus("音频为空或超过 5 MB 限制，已丢弃。");
          return;
        }
        const url = URL.createObjectURL(blob);
        captureUrlRef.current = url;
        setCapture({ kind: "audio", blob, url, mimeType: blob.type, size: blob.size, capturedAt: recordingStartedAtRef.current ?? new Date().toISOString() });
        recordingStartedAtRef.current = null;
        setStatus("短音频片段已录制 · 仅保存在当前页面内存中，未上传或分析");
      };
      recorder.start(250);
      recordingStartedAtRef.current = new Date().toISOString();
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

  async function uploadImage() {
    if (!capture || capture.kind !== "image") {
      setStatus("目前只允许上传图像；音频仍保留在本地。");
      return;
    }
    setUploading(true);
    try {
      const form = new FormData();
      form.append("file", capture.blob, "camera-capture.jpg");
      form.append("source", "camera-front");
      form.append("captured_at", capture.capturedAt);
      form.append("consent_granted", "true");
      const response = await apiFetch(`/api/v1/life/${encodeURIComponent(entityId)}/media`, {
        method: "POST",
        body: form
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail ?? "图像上传失败");
      setUploadedMediaRef(data.media_ref as string);
      setStatus(`图像已进入临时感知缓冲区 · ${data.mime_type} · 约 60 秒后自动过期 · 尚未调用 AI`);
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "图像上传失败");
    } finally {
      setUploading(false);
    }
  }

  async function uploadAudio() {
    if (!capture || capture.kind !== "audio") return;
    setUploading(true);
    try {
      const wav = await encodePcmWav16kMono(capture.blob);
      if (!wav.size || wav.size > MAX_AUDIO_BYTES) throw new Error("转换后的 WAV 音频超过 5 MB 限制。");
      const form = new FormData();
      form.append("file", wav, "microphone-capture.wav");
      form.append("source", "microphone");
      form.append("captured_at", capture.capturedAt);
      form.append("consent_granted", "true");
      const response = await apiFetch("/api/v1/life/" + encodeURIComponent(entityId) + "/media/audio", { method: "POST", body: form });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail ?? "音频上传失败");
      setUploadedMediaRef(data.media_ref as string);
      setStatus("音频已通过服务端 WAV 解码校验 · " + data.duration_ms + " ms · 60 秒临时缓冲 · 尚未调用 AI");
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "音频上传失败");
    } finally {
      setUploading(false);
    }
  }

  async function perceiveImage() {
    if (!uploadedMediaRef) return;
    setPerceiving(true);
    try {
      const response = await apiFetch(
        `/api/v1/life/${encodeURIComponent(entityId)}/media/${encodeURIComponent(uploadedMediaRef)}/perceive`,
        { method: "POST" }
      );
      const data = await response.json();
      if (!response.ok) {
        if (response.status === 404 || response.status === 502) setUploadedMediaRef(null);
        throw new Error(data.detail ?? "媒体分析失败");
      }
      setUploadedMediaRef(null);
      const findings = Array.isArray(data.findings) ? data.findings : [];
      const summary = findings.slice(0, 3).map((item: { statement?: string; evidence_status?: string }) =>
        `${item.evidence_status === "model_inference" ? "推断" : "观察"}：${item.statement ?? ""}`
      ).join("；");
      setStatus(findings.length
        ? `媒体分析完成，已写入 ${data.memory_ids?.length ?? 0} 条待验证情景记忆。原始媒体未长期保存。 ${summary}`
        : "模型未返回可保存的发现。原始媒体未长期保存。");
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "媒体分析失败");
    } finally {
      setPerceiving(false);
    }
  }

  return (
    <section className="sensor-capture panel" aria-label="主动传感器采集">
      <div className="panel-head"><span><Camera size={15}/> 06 / SENSOR INPUT</span><span className="live-tag">USER CONTROLLED</span></div>
      <p className="sensor-disclaimer">摄像头和麦克风都必须由你主动开启。图像或音频可分别上传到本服务的 60 秒临时缓冲区；只有再点击分析按钮才会发送给已配置的模型并保存带来源和不确定性的观察记录。音频上传前会转换为单声道 16 kHz、16-bit PCM WAV，服务端重新核验真实编码与时长。</p>
      <div className="sensor-actions">
        <button type="button" disabled={busy || mode !== "idle"} onClick={startCamera}><Camera size={14}/> 开启摄像头</button>
        <button type="button" disabled={busy || mode !== "idle"} onClick={startRecording}><Mic size={14}/> 录制短音频</button>
        {mode === "camera" && <button type="button" onClick={takePhoto}><Camera size={14}/> 捕获单帧</button>}
        {mode === "recording" && <button type="button" className="sensor-stop" onClick={stopRecording}><Square size={13}/> 停止录音</button>}
        {mode === "camera" && <button type="button" className="sensor-stop" onClick={() => { stopCamera(); setStatus("摄像头已停止"); }}><X size={13}/> 关闭摄像头</button>}
      </div>
      <video ref={videoRef} className={mode === "camera" ? "sensor-video visible" : "sensor-video"} muted playsInline aria-label="本地摄像头预览" />
      {capture && <div className="sensor-result">
        {capture.kind === "image" ? <img src={capture.url} alt="本地捕获的单帧图像"/> : <audio src={capture.url} controls />}
        <div><small>{capture.kind.toUpperCase()} · {capture.mimeType} · {(capture.size / 1024).toFixed(1)} KB</small><small>{capture.capturedAt}</small></div>
        {capture.kind === "image" && <button type="button" disabled={uploading || perceiving} onClick={uploadImage}>{uploading ? "正在上传..." : "主动上传图像"}</button>}
        {capture.kind === "audio" && <button type="button" disabled={uploading || perceiving} onClick={uploadAudio}>{uploading ? "正在转换并上传..." : "主动上传音频"}</button>}
        {uploadedMediaRef && <button type="button" disabled={perceiving} onClick={perceiveImage}>{perceiving ? "模型分析中..." : "分析媒体并写入记忆"}</button>}
        <button type="button" onClick={clearCapture}>清除本地采集</button>
      </div>}
      <p className={mode === "recording" ? "sensor-status recording" : "sensor-status"} role="status">{status}</p>
    </section>
  );
}
