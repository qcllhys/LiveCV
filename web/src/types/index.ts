export type Candidate = {
  id: string;
  name: string;
  target_role: string;
  resume_text: string;
  jd_text: string;
  chunk_count: number;
  created_at: string;
  profile: {
    name: string;
    skills: string[];
    summary: string;
    quantified_result_count: number;
  };
};

export type Evidence = {
  id: string;
  title: string;
  source: string;
  content: string;
  score: number;
};

export type Diagnosis = {
  id?: string;
  score: number;
  dimension: string;
  subscores: Record<string, number>;
  gaps: string[];
  suggestions: string[];
  highlights: string[];
  improved_outline: string[];
  analysis_trace: string[];
};

export type InterviewSession = {
  id: string;
  candidate_id: string;
  status: "running" | "completed";
  current_question: string | null;
  questions: string[];
  answers: Array<{ question: string; answer: string }>;
  diagnoses: Diagnosis[];
  latest_diagnosis?: Diagnosis;
  progress: { answered: number; total: number };
  interview_type: "resume" | "job";
  difficulty: "easy" | "medium" | "hard";
  jd_text: string;
  current_focus?: {
    dimension?: string;
    difficulty?: string;
    adaptive?: string;
  } | null;
  agents?: AgentBinding[];
};

export type ResumeDraft = {
  id: string;
  name: string;
  target_role: string;
  status: "collecting" | "finalized";
  profile: Record<string, unknown> & {
    name?: string;
    target_role?: string;
    answers?: Record<string, string>;
  };
  resume_markdown: string;
  candidate_id?: string | null;
  messages: Array<{
    id: string;
    role: "user" | "assistant";
    content: string;
    created_at: string;
  }>;
  progress: { answered: number; total: number };
  ready_to_finalize: boolean;
};

export type AgentBinding = {
  binding_id: string;
  entity_type: string;
  entity_id: string;
  role: string;
  agent: {
    id: string;
    name: string;
    principal_id: string;
    parent_agent_id?: string | null;
    model_fingerprint: string;
    status: string;
  };
  work_order_id: string;
  mandate_id: string;
  capabilities: string[];
  resources: string[];
};

export type ModelKind = "llm" | "asr" | "tts";

export type ModelServiceConfig = {
  provider: string;
  base_url: string;
  api_key: string;
  model: string;
  voice: string;
  clear_api_key: boolean;
  api_key_set: boolean;
  api_key_masked: string;
};

export type ModelProviderOption = {
  id: string;
  label: string;
  description: string;
};

export type ModelSettings = {
  config: Record<ModelKind, ModelServiceConfig>;
  options: Record<
    ModelKind,
    { providers: ModelProviderOption[]; models: string[] }
  > & { voices: string[] };
  status: Record<
    ModelKind,
    { configured: boolean; local: boolean; label: string }
  >;
  storage: string;
};

export type TabId =
  | "chat"
  | "mock"
  | "diagnosis"
  | "resume"
  | "jd"
  | "radar"
  | "knowledge"
  | "responsibility";
