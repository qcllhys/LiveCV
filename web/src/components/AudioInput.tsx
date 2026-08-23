"use client";

import { useEffect, useRef, useState } from "react";
import { LoaderCircle, Mic, Square, Upload } from "lucide-react";
import { transcribeAudio } from "@/lib/api";
import { createRecognition } from "@/lib/speech";
import type { ModelServiceConfig } from "@/types";

type Props = {
  onText: (text: string) => void;
  disabled?: boolean;
  asr?: ModelServiceConfig;
};

export function AudioInput({ onText, disabled, asr }: Props) {
  const [listening, setListening] = useState(false);
  const [recording, setRecording] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [error, setError] = useState("");
  const recognitionRef = useRef<SpeechRecognition | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const serverAsrEnabled = Boolean(asr && asr.provider !== "browser");

  useEffect(
    () => () => {
      recognitionRef.current?.stop();
      const recorder = recorderRef.current;
      if (recorder && recorder.state !== "inactive") {
        recorder.onstop = null;
        recorder.stop();
        recorder.stream.getTracks().forEach((track) => track.stop());
      }
    },
    [],
  );

  function liveRecognition() {
    if (listening) {
      recognitionRef.current?.stop();
      return;
    }
    setError("");
    const recognition = createRecognition(
      onText,
      () => setListening(false),
      (message) => {
        setError(message);
        setListening(false);
      },
    );
    if (!recognition) {
      setError("当前浏览器不支持实时语音识别，请使用 Chrome/Edge 或录音上传。");
      return;
    }
    recognitionRef.current = recognition;
    setListening(true);
    recognition.start();
  }

  async function sendAudio(blob: Blob | File) {
    setTranscribing(true);
    setError("");
    try {
      onText(await transcribeAudio(blob));
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "转写失败");
    } finally {
      setTranscribing(false);
    }
  }

  async function toggleRecording() {
    if (recording) {
      recorderRef.current?.stop();
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const recorder = new MediaRecorder(stream);
      chunksRef.current = [];
      recorder.ondataavailable = (event) => chunksRef.current.push(event.data);
      recorder.onstop = () => {
        stream.getTracks().forEach((track) => track.stop());
        setRecording(false);
        const blob = new Blob(chunksRef.current, { type: recorder.mimeType || "audio/webm" });
        void sendAudio(blob);
      };
      recorderRef.current = recorder;
      recorder.start();
      setRecording(true);
    } catch {
      setError("无法访问麦克风，请检查浏览器权限。");
    }
  }

  return (
    <div className="audio-tools">
      <button
        type="button"
        className={listening ? "recording" : ""}
        onClick={liveRecognition}
        disabled={disabled || transcribing}
        title="浏览器实时语音转文字"
      >
        <Mic size={17} />
        {listening ? "正在听…" : "实时转写"}
      </button>
      <button
        type="button"
        className={recording ? "recording" : ""}
        onClick={() => void toggleRecording()}
        disabled={disabled || transcribing || !serverAsrEnabled}
        title={
          serverAsrEnabled
            ? `录音后发送到 ${asr?.model || "服务端 ASR"}`
            : "请先在模型控制台选择服务端 ASR"
        }
      >
        {recording ? <Square size={15} /> : <Mic size={17} />}
        {recording ? "停止录音" : "录音 ASR"}
      </button>
      <label
        className={`audio-upload ${!serverAsrEnabled ? "disabled" : ""}`}
        title={
          serverAsrEnabled
            ? `使用 ${asr?.model || "服务端 ASR"} 转写`
            : "请先在模型控制台选择服务端 ASR"
        }
      >
        {transcribing ? <LoaderCircle className="spin" size={16} /> : <Upload size={16} />}
        上传音频
        <input
          type="file"
          accept="audio/*"
          disabled={disabled || transcribing || !serverAsrEnabled}
          onChange={(event) => {
            const selected = event.target.files?.[0];
            if (selected) void sendAudio(selected);
            event.target.value = "";
          }}
        />
      </label>
      {error && <span className="audio-error">{error}</span>}
    </div>
  );
}
