import { useEffect, useRef, useState, type FormEvent } from "react";
import { Mic, MicOff, Send, Volume2, VolumeX } from "lucide-react";
import { parseLifeCommand } from "./voice-command";

type RecognitionAlternativeLike = { transcript: string };
type RecognitionResultLike = ArrayLike<RecognitionAlternativeLike> & { isFinal?: boolean };
type RecognitionEventLike = { results: ArrayLike<RecognitionResultLike> };
type RecognitionErrorLike = { error?: string };
type RecognitionLike = {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((event: RecognitionEventLike) => void) | null;
  onerror: ((event: RecognitionErrorLike) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
};
type RecognitionConstructor = new () => RecognitionLike;
type SpeechWindow = Window & {
  SpeechRecognition?: RecognitionConstructor;
  webkitSpeechRecognition?: RecognitionConstructor;
};

type Props = {
  disabled: boolean;
  onCommand: (action: string) => Promise<boolean>;
};

export default function VoiceCommandPanel({ disabled, onCommand }: Props) {
  const [input, setInput] = useState("");
  const [listening, setListening] = useState(false);
  const [voiceReply, setVoiceReply] = useState(true);
  const [status, setStatus] = useState("语音控制待命 · 仅识别明确支持的动作指令");
  const recognitionRef = useRef<RecognitionLike | null>(null);
  const busyRef = useRef(false);

  useEffect(() => () => {
    recognitionRef.current?.stop();
    recognitionRef.current = null;
    if (typeof window !== "undefined" && "speechSynthesis" in window) window.speechSynthesis.cancel();
  }, []);

  function speak(message: string) {
    if (!voiceReply || typeof window === "undefined" || !("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(message);
    utterance.lang = "zh-CN";
    utterance.rate = 1;
    window.speechSynthesis.speak(utterance);
  }

  async function dispatch(phrase: string) {
    if (disabled || busyRef.current) return;
    const action = parseLifeCommand(phrase);
    if (!action) {
      setStatus(`未识别为支持的动作指令：${phrase}`);
      speak("我还不能执行这条指令，请使用已列出的动作命令。");
      return;
    }
    busyRef.current = true;
    setStatus(`正在执行：${action}`);
    try {
      const success = await onCommand(action);
      const response = success
        ? `指令已接收：${action}。当前仅更新模拟状态，尚未驱动 3D 人体动作。`
        : `指令接收失败：${action}`;
      setStatus(response);
      speak(success ? `已接收${action}指令，但尚未驱动人体动作。` : "指令接收失败。");
    } finally {
      busyRef.current = false;
    }
  }

  function startListening() {
    if (disabled || listening) return;
    const speechWindow = window as SpeechWindow;
    const Constructor = speechWindow.SpeechRecognition ?? speechWindow.webkitSpeechRecognition;
    if (!Constructor) {
      setStatus("当前浏览器不支持语音识别，请使用文字指令。");
      return;
    }
    const recognition = new Constructor();
    recognition.lang = "zh-CN";
    recognition.continuous = false;
    recognition.interimResults = false;
    recognition.onresult = (event) => {
      const phrase = Array.from(event.results)
        .filter((result) => result.isFinal !== false)
        .map((result) => result[0]?.transcript ?? "")
        .join("").trim();
      if (phrase) {
        setInput(phrase);
        void dispatch(phrase);
      }
    };
    recognition.onerror = (event) => {
      setStatus(event.error === "not-allowed"
        ? "麦克风权限被拒绝；可改用文字指令。"
        : `语音识别暂不可用：${event.error ?? "unknown"}`);
      setListening(false);
    };
    recognition.onend = () => setListening(false);
    recognitionRef.current = recognition;
    try {
      recognition.start();
      setListening(true);
      setStatus("正在聆听 · 请说出一个明确动作指令");
    } catch {
      setListening(false);
      setStatus("无法启动麦克风；请检查浏览器权限或使用文字指令。");
    }
  }

  function stopListening() {
    recognitionRef.current?.stop();
    setListening(false);
    setStatus("语音监听已停止");
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const phrase = input.trim();
    if (phrase) void dispatch(phrase);
  }

  return (
    <section className="voice-command" aria-label="语音与文字指令">
      <div className="voice-command-head">
        <span>VOICE / TEXT COMMAND</span>
        <button type="button" className="voice-toggle" onClick={() => setVoiceReply(value => !value)} aria-pressed={voiceReply}>
          {voiceReply ? <Volume2 size={13}/> : <VolumeX size={13}/>}
          {voiceReply ? "语音反馈 ON" : "语音反馈 OFF"}
        </button>
      </div>
      <form onSubmit={submit} className="voice-command-form">
        <input
          value={input}
          onChange={event => setInput(event.target.value)}
          placeholder="输入：站起来 / 坐下 / 挥手 / 停止"
          aria-label="动作指令"
          disabled={disabled}
        />
        <button type="submit" disabled={disabled || !input.trim()} aria-label="发送文字指令"><Send size={14}/></button>
        <button type="button" onClick={listening ? stopListening : startListening} disabled={disabled} aria-label={listening ? "停止语音监听" : "开始语音监听"}>
          {listening ? <MicOff size={14}/> : <Mic size={14}/>}
        </button>
      </form>
      <p className={listening ? "voice-command-status listening" : "voice-command-status"}>{status}</p>
      <small>当前为本地白名单动作映射，不是自由对话或 AI 意图理解。语音识别能力取决于浏览器及其语音服务；部分浏览器可能将音频交由厂商服务处理，并非保证离线识别。</small>
    </section>
  );
}
