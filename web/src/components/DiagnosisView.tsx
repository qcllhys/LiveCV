"use client";

import { FormEvent, useState } from "react";
import { BrainCircuit, LoaderCircle, RotateCcw } from "lucide-react";
import { api } from "@/lib/api";
import type {
  Candidate,
  Diagnosis,
  ModelKind,
  ModelServiceConfig,
} from "@/types";
import { AudioInput } from "./AudioInput";
import { DiagnosisCard } from "./DiagnosisCard";

export function DiagnosisView({
  candidate,
  models,
}: {
  candidate: Candidate;
  models?: Record<ModelKind, ModelServiceConfig>;
}) {
  const [question, setQuestion] = useState("请介绍一个你最有挑战的项目。");
  const [answer, setAnswer] = useState("");
  const [result, setResult] = useState<Diagnosis | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!question.trim() || !answer.trim()) return;
    setLoading(true);
    setError("");
    try {
      setResult(
        await api<Diagnosis>("/api/diagnoses", {
          method: "POST",
          body: JSON.stringify({
            candidate_id: candidate.id,
            question,
            answer,
          }),
        }),
      );
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "诊断失败");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="analysis-page">
      <div className="page-heading">
        <div><span className="eyebrow">ANSWER LAB</span><h2>单题回答诊断</h2><p>输入问题与回答，或通过麦克风 / 音频完成 ASR 转写。</p></div>
        {result && <button className="secondary-button" onClick={() => setResult(null)}><RotateCcw size={16} />重新诊断</button>}
      </div>
      <div className={`diagnosis-layout ${result ? "with-result" : ""}`}>
        <form className="diagnosis-form panel" onSubmit={(event) => void submit(event)}>
          <label>面试问题<textarea value={question} onChange={(event) => setQuestion(event.target.value)} rows={3} /></label>
          <label>候选人回答<textarea value={answer} onChange={(event) => setAnswer(event.target.value)} rows={12} placeholder="输入回答，建议包含背景、任务、个人行动和结果……" /></label>
          <AudioInput
            asr={models?.asr}
            onText={(text) => setAnswer((current) => `${current}${current ? "\n" : ""}${text}`)}
            disabled={loading}
          />
          <div className="answer-stats"><span>{answer.length} 字</span><span>建议 150–500 字</span></div>
          {error && <p className="form-error">{error}</p>}
          <button className="primary-button" disabled={loading || !question.trim() || !answer.trim()}>
            {loading ? <LoaderCircle className="spin" size={18} /> : <BrainCircuit size={18} />}
            {loading ? "正在分析…" : "开始诊断"}
          </button>
        </form>
        {result ? (
          <DiagnosisCard result={result} />
        ) : (
          <div className="diagnosis-placeholder">
            <BrainCircuit size={36} />
            <h3>诊断结果会显示在这里</h3>
            <p>评分覆盖结构、证据、相关性、技术深度和个人行动，并给出可执行改写路径。</p>
          </div>
        )}
      </div>
    </div>
  );
}
