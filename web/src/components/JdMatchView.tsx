"use client";

import { FormEvent, useState } from "react";
import { ArrowRight, Check, LoaderCircle, Target, X } from "lucide-react";
import { api } from "@/lib/api";
import type { Candidate } from "@/types";

type MatchResult = {
  coverage: number;
  matched_keywords: string[];
  missing_keywords: string[];
  seniority: string;
  advice: string[];
  packaging_rules: string[];
  analysis_trace: string[];
};

export function JdMatchView({
  candidate,
  onCandidateChanged,
}: {
  candidate: Candidate;
  onCandidateChanged: () => void;
}) {
  const [jd, setJd] = useState(candidate.jd_text || "");
  const [result, setResult] = useState<MatchResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (jd.trim().length < 10) return;
    setLoading(true);
    setError("");
    try {
      setResult(
        await api<MatchResult>(`/api/candidates/${candidate.id}/jd-match`, {
          method: "POST",
          body: JSON.stringify({ jd_text: jd }),
        }),
      );
      onCandidateChanged();
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "匹配失败");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="analysis-page">
      <div className="page-heading">
        <div><span className="eyebrow">ROLE FIT</span><h2>简历 × JD 匹配</h2><p>识别关键词覆盖、缺失项和职级信号，建议只基于真实经历定向包装。</p></div>
      </div>
      <div className="jd-layout">
        <form className="panel jd-form" onSubmit={(event) => void submit(event)}>
          <label>目标职位描述<textarea value={jd} onChange={(event) => setJd(event.target.value)} rows={18} placeholder="粘贴完整 JD……" /></label>
          {error && <p className="form-error">{error}</p>}
          <button className="primary-button" disabled={loading || jd.trim().length < 10}>
            {loading ? <LoaderCircle className="spin" size={18} /> : <Target size={18} />}
            计算岗位匹配度
          </button>
        </form>
        {result ? (
          <section className="match-result panel">
            <div className="match-score">
              <div style={{ "--coverage": `${result.coverage * 3.6}deg` } as React.CSSProperties}><strong>{result.coverage}%</strong></div>
              <span>关键词覆盖率</span>
              <b>{result.seniority}</b>
            </div>
            <div className="keyword-block matched"><h3><Check size={17} />已覆盖</h3><div>{result.matched_keywords.map((word) => <span key={word}>{word}</span>)}</div></div>
            <div className="keyword-block missing"><h3><X size={17} />待补强</h3><div>{result.missing_keywords.map((word) => <span key={word}>{word}</span>)}</div></div>
            <div className="advice-block"><h3>定向包装建议</h3><ol>{result.advice.map((item) => <li key={item}><ArrowRight size={15} />{item}</li>)}</ol></div>
            <div className="truth-rules">{result.packaging_rules.map((item) => <p key={item}><Check size={14} />{item}</p>)}</div>
          </section>
        ) : (
          <div className="match-placeholder"><Target size={38} /><h3>等待职位描述</h3><p>匹配结果将同时显示覆盖项、缺失项、职级判断和可执行修改建议。</p></div>
        )}
      </div>
    </div>
  );
}
