"use client";

import { synthesizeSpeech } from "@/lib/api";
import type { ModelServiceConfig } from "@/types";

let activeAudio: HTMLAudioElement | null = null;
let activeSource = "";
let speechGeneration = 0;

function stopActiveRemoteSpeech(): void {
  if (activeAudio) {
    activeAudio.pause();
    activeAudio.src = "";
    activeAudio = null;
  }
  if (activeSource) {
    URL.revokeObjectURL(activeSource);
    activeSource = "";
  }
}

function speakInBrowser(text: string): void {
  if (typeof window === "undefined" || !window.speechSynthesis || !text) return;
  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = "zh-CN";
  utterance.rate = 1;
  window.speechSynthesis.speak(utterance);
}

export async function speak(
  text: string,
  tts?: ModelServiceConfig,
): Promise<void> {
  if (!text) return;
  const generation = ++speechGeneration;
  stopActiveRemoteSpeech();
  if (typeof window !== "undefined" && window.speechSynthesis) {
    window.speechSynthesis.cancel();
  }
  if (!tts || tts.provider === "browser") {
    speakInBrowser(text);
    return;
  }
  try {
    const blob = await synthesizeSpeech(text);
    if (generation !== speechGeneration) return;
    const source = URL.createObjectURL(blob);
    const audio = new Audio(source);
    activeAudio = audio;
    activeSource = source;
    const release = () => {
      if (activeAudio === audio) activeAudio = null;
      if (activeSource === source) activeSource = "";
      URL.revokeObjectURL(source);
    };
    audio.addEventListener("ended", release, { once: true });
    audio.addEventListener("error", release, { once: true });
    try {
      await audio.play();
    } catch (error) {
      release();
      throw error;
    }
  } catch {
    // 服务端 TTS 临时失败时仍保证面试流程可继续。
    if (generation === speechGeneration) speakInBrowser(text);
  }
}

export function createRecognition(
  onText: (text: string) => void,
  onEnd: () => void,
  onError: (message: string) => void,
): SpeechRecognition | null {
  const Constructor = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Constructor) return null;
  const recognition = new Constructor();
  recognition.lang = "zh-CN";
  recognition.continuous = false;
  recognition.interimResults = false;
  recognition.onresult = (event) => {
    const text = Array.from(event.results)
      .map((result) => result[0].transcript)
      .join("");
    onText(text);
  };
  recognition.onerror = (event) => onError(`麦克风识别失败：${event.error}`);
  recognition.onend = onEnd;
  return recognition;
}
