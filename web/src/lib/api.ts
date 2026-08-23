import type {
  Candidate,
  ModelKind,
  ModelServiceConfig,
  ModelSettings,
} from "@/types";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL || "/backend-api";

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  if (init?.body && !(init.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
    cache: "no-store",
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new Error(payload?.detail || `请求失败（${response.status}）`);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export async function loadCandidates(): Promise<Candidate[]> {
  const data = await api<{ items: Candidate[] }>("/api/candidates");
  return data.items;
}

export async function deleteCandidate(candidateId: string): Promise<void> {
  return api<void>(`/api/candidates/${candidateId}`, {
    method: "DELETE",
  });
}

export async function streamCandidateChat(
  candidateId: string,
  question: string,
  conversationId: string | null,
  onEvent: (event: Record<string, unknown>) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(`${API_BASE}/api/candidates/${candidateId}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, conversation_id: conversationId }),
    signal,
  });
  if (!response.ok || !response.body) {
    throw new Error(`对话连接失败（${response.status}）`);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop() || "";
    for (const block of blocks) {
      const line = block.split("\n").find((item) => item.startsWith("data: "));
      if (!line) continue;
      onEvent(JSON.parse(line.slice(6)) as Record<string, unknown>);
    }
    if (done) break;
  }
}

export async function transcribeAudio(file: File | Blob): Promise<string> {
  const form = new FormData();
  form.append("file", file, file instanceof File ? file.name : "recording.webm");
  const data = await api<{ text: string }>("/api/audio/transcribe", {
    method: "POST",
    body: form,
  });
  return data.text;
}

export async function loadModelSettings(): Promise<ModelSettings> {
  return api<ModelSettings>("/api/settings/models");
}

export async function saveModelSettings(
  config: Record<ModelKind, ModelServiceConfig>,
): Promise<ModelSettings> {
  const payload = Object.fromEntries(
    (["llm", "asr", "tts"] as ModelKind[]).map((kind) => [
      kind,
      {
        provider: config[kind].provider,
        base_url: config[kind].base_url,
        api_key: config[kind].api_key,
        model: config[kind].model,
        voice: config[kind].voice,
        clear_api_key: config[kind].clear_api_key,
      },
    ]),
  );
  return api<ModelSettings>("/api/settings/models", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export type ModelTestResult = {
  service: ModelKind;
  ok: boolean;
  provider: string;
  model: string;
  latency_ms: number;
  detail: string;
};

export async function testModelService(
  service: ModelKind,
): Promise<ModelTestResult> {
  return api<ModelTestResult>("/api/settings/models/test", {
    method: "POST",
    body: JSON.stringify({ service }),
  });
}

export async function synthesizeSpeech(text: string): Promise<Blob> {
  const response = await fetch(`${API_BASE}/api/audio/speech`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
    cache: "no-store",
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new Error(payload?.detail || `语音合成失败（${response.status}）`);
  }
  return response.blob();
}
