"use client";

import { useEffect, useState } from "react";
import {
  Bot,
  CheckCircle2,
  Gauge,
  LoaderCircle,
  RefreshCw,
  Sparkles,
} from "lucide-react";
import { api } from "@/lib/api";
import type { Candidate } from "@/types";

type Section = {
  title: string;
  preview: string;
  score: number;
  star: number;
  quantification: number;
  technical_decision: number;
  personal_contribution: number;
  issues: string[];
};

type Analysis = {
  overall_score: number;
  summary: string;
  sections: Section[];
  analysis_trace: string[];
};

export function ResumeAnalysisView({ candidate }: { candidate: Candidate }) {
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [overview, setOverview] = useState<Record<string, unknown> | null>(null);
  const [loading, setLoading] = useState(true);
  const [agentsLoading, setAgentsLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    setLoading(true);
    api<Analysis>(`/api/candidates/${candidate.id}/resume-analysis`)
      .then(setAnalysis)
      .catch((requestError: Error) => setError(requestError.message))
      .finally(() => setLoading(false));
  }, [candidate.id]);

  async function runAgents() {
    setAgentsLoading(true);
    setError("");
    try {
      setOverview(
        await api<Record<string, unknown>>(`/api/candidates/${candidate.id}/overview`, {
          method: "POST",
        }),
      );
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "专家协作失败");
    } finally {
      setAgentsLoading(false);
    }
  }

  if (loading) return <div className="view-loading"><LoaderCircle className="spin" />正在逐段检查简历…</div>;
  if (!analysis) return <p className="form-error">{error || "没有分析结果"}</p>;

  return (
    <div className="analysis-page">
      <div className="page-heading">
        <div><span className="eyebrow">RESUME AUDIT</span><h2>段落级简历体检</h2><p>不只数关键词：检查 STAR、量化、技术决策和个人贡献。</p></div>
        <button className="secondary-button" onClick={() => void runAgents()} disabled={agentsLoading}>
          {agentsLoading ? <LoaderCircle className="spin" size={16} /> : <Bot size={16} />}
          专家 Agents 并行审阅
        </button>
      </div>
      <section className="resume-summary panel">
        <div className="summary-score"><Gauge size={24} /><strong>{analysis.overall_score}</strong><span>整体质量</span></div>
        <div><h3>{analysis.overall_score >= 75 ? "简历主干较完整" : "简历有明显补强空间"}</h3><p>{analysis.summary}</p></div>
      </section>
      {overview && (
        <div className="agents-banner">
          <Sparkles size={18} />
          <p><strong>多 Agent 协作完成</strong>：简历专家、JD 专家（如有 JD）与能力雷达专家已通过并发池完成独立分析。</p>
          <CheckCircle2 size={18} />
        </div>
      )}
      {error && <p className="form-error">{error}</p>}
      <div className="section-list">
        {analysis.sections.map((section, index) => (
          <article className="resume-section panel" key={`${section.title}-${index}`}>
            <div className="section-head">
              <div><span>{String(index + 1).padStart(2, "0")}</span><h3>{section.title}</h3></div>
              <strong className={section.score >= 75 ? "good" : section.score >= 55 ? "medium" : "weak"}>{section.score}</strong>
            </div>
            <p className="section-preview">{section.preview}</p>
            <div className="metric-bars">
              {[
                ["STAR 结构", section.star],
                ["量化程度", section.quantification],
                ["技术决策", section.technical_decision],
                ["个人贡献", section.personal_contribution],
              ].map(([name, score]) => (
                <div key={name as string}><span>{name}</span><i><b style={{ width: `${score}%` }} /></i><strong>{score}</strong></div>
              ))}
            </div>
            <div className="issue-list">{section.issues.map((issue) => <span key={issue}>{issue}</span>)}</div>
          </article>
        ))}
      </div>
      <details className="trace-panel wide">
        <summary><RefreshCw size={15} />查看分析过程</summary>
        {analysis.analysis_trace.map((item, index) => <div key={item}><span>{index + 1}</span><CheckCircle2 size={15} /><p>{item}</p></div>)}
      </details>
    </div>
  );
}
