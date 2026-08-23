"use client";

import { FormEvent, useState } from "react";
import {
  ArrowRight,
  BriefcaseBusiness,
  Download,
  FileSearch,
  LoaderCircle,
  Mic2,
  Play,
  Printer,
  Volume2,
} from "lucide-react";
import { API_BASE, api } from "@/lib/api";
import { speak } from "@/lib/speech";
import type {
  Candidate,
  InterviewSession,
  ModelKind,
  ModelServiceConfig,
} from "@/types";
import { AudioInput } from "./AudioInput";
import { DiagnosisCard } from "./DiagnosisCard";

type InterviewReport = {
  average_score: number;
  answered_count: number;
  top_gaps: string[];
  interview_type: "resume" | "job";
  dimension_scores: Record<string, number>;
  jd_match?: { score?: number } | null;
};

export function MockInterviewView({
  candidate,
  models,
}: {
  candidate: Candidate;
  models?: Record<ModelKind, ModelServiceConfig>;
}) {
  const [session, setSession] = useState<InterviewSession | null>(null);
  const [answer, setAnswer] = useState("");
  const [report, setReport] = useState<InterviewReport | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [interviewType, setInterviewType] = useState<"resume" | "job">(
    candidate.jd_text ? "job" : "resume",
  );
  const [jdText, setJdText] = useState(candidate.jd_text || "");
  const [difficulty, setDifficulty] = useState<"easy" | "medium" | "hard">("medium");
  const [questionCount, setQuestionCount] = useState(5);

  async function start() {
    setLoading(true);
    setError("");
    try {
      const created = await api<InterviewSession>("/api/interviews", {
        method: "POST",
        body: JSON.stringify({
          candidate_id: candidate.id,
          mode: "ai_interviewer",
          interview_type: interviewType,
          jd_text: interviewType === "job" ? jdText : "",
          difficulty,
          question_count: questionCount,
        }),
      });
      setSession(created);
      setReport(null);
      if (created.current_question) {
        void speak(created.current_question, models?.tts);
      }
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "启动失败");
    } finally {
      setLoading(false);
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!session || !answer.trim()) return;
    setLoading(true);
    setError("");
    try {
      const updated = await api<InterviewSession>(`/api/interviews/${session.id}/answers`, {
        method: "POST",
        body: JSON.stringify({ answer }),
      });
      setSession(updated);
      setAnswer("");
      if (updated.current_question) {
        void speak(updated.current_question, models?.tts);
      }
      if (updated.status === "completed") {
        setReport(await api<InterviewReport>(`/api/interviews/${session.id}/report`));
      }
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "提交失败");
    } finally {
      setLoading(false);
    }
  }

  if (!session) {
    return (
      <div className="mock-start">
        <div className="mock-hero">
          <span className="eyebrow">REAL-TIME MOCK INTERVIEW</span>
          <h2>选择面试方式，再开始实战</h2>
          <p>题目会结合简历证据、岗位要求和上一题暴露的差距滚动调整。你可用文字或语音作答，每题立即获得诊断。</p>
          <div className="interview-type-grid">
            <button className={interviewType === "resume" ? "active" : ""} onClick={() => setInterviewType("resume")}>
              <FileSearch size={20} /><span><strong>简历深挖</strong><small>只围绕个人项目与经历追问</small></span>
            </button>
            <button className={interviewType === "job" ? "active" : ""} onClick={() => setInterviewType("job")}>
              <BriefcaseBusiness size={20} /><span><strong>JD 定向面试</strong><small>对照岗位要求验证匹配与差距</small></span>
            </button>
          </div>
          {interviewType === "job" && <label className="mock-jd-input">岗位 JD<textarea value={jdText} onChange={(event) => setJdText(event.target.value)} rows={5} placeholder="粘贴完整职位描述（至少 10 个字符）……" /></label>}
          <div className="mock-options">
            <label>难度<select value={difficulty} onChange={(event) => setDifficulty(event.target.value as "easy" | "medium" | "hard")}><option value="easy">基础</option><option value="medium">进阶</option><option value="hard">高压</option></select></label>
            <label>题目数<select value={questionCount} onChange={(event) => setQuestionCount(Number(event.target.value))}><option value={3}>3 题</option><option value={5}>5 题</option><option value={8}>8 题</option></select></label>
          </div>
          <div className="mock-flow">
            <span><b>1</b>AI 出题 + TTS</span><i /><span><b>2</b>语音 / 文字作答</span><i /><span><b>3</b>即时诊断</span><i /><span><b>4</b>总结报告</span>
          </div>
          <button className="primary-button large" onClick={() => void start()} disabled={loading}>
            {loading ? <LoaderCircle className="spin" size={19} /> : <Play size={19} fill="currentColor" />}
            开始 {questionCount} 题{interviewType === "job" ? " JD 定向" : "简历深挖"}面试
          </button>
          {error && <p className="form-error">{error}</p>}
        </div>
        <aside className="mock-profile panel">
          <span className="large-avatar">{candidate.name.slice(0, 1)}</span>
          <h3>{candidate.name}</h3>
          <p>{candidate.target_role || "通用技术岗位"}</p>
          <div><span>题目来源</span><strong>{interviewType === "job" ? "简历 + JD" : "简历证据"}</strong></div>
          <div><span>回答方式</span><strong>文字 / 实时语音 / ASR</strong></div>
          <div><span>诊断方式</span><strong>逐题自适应 + 总结报告</strong></div>
          <div><span>责任追溯</span><strong>面试官 / 评估 Agent 分权</strong></div>
        </aside>
      </div>
    );
  }

  if (session.status === "completed" && report) {
    return (
      <div className="report-page printable">
        <div className="page-heading">
          <div><span className="eyebrow">INTERVIEW REPORT</span><h2>模拟面试完成</h2><p>{candidate.name} · {candidate.target_role || "通用技术岗位"}</p></div>
          <div className="report-actions">
            <a className="secondary-button" href={`${API_BASE}/api/interviews/${session.id}/report.md`}><Download size={16} />Markdown</a>
            <button className="primary-button" onClick={() => window.print()}><Printer size={16} />导出 PDF</button>
          </div>
        </div>
        <div className="report-overview panel">
          <div className="report-score"><strong>{report.average_score}</strong><span>综合得分</span></div>
          <div><strong>{report.answered_count}</strong><span>完成题目</span></div>
          <div><strong>{report.top_gaps.length}</strong><span>重点差距</span></div>
          <div><strong>{report.interview_type === "job" ? "JD" : "CV"}</strong><span>面试类型</span></div>
        </div>
        <section className="panel report-gaps"><h3>能力维度</h3><ul>{Object.entries(report.dimension_scores).map(([name, score]) => <li key={name}>{name}：{score} 分</li>)}</ul></section>
        <section className="panel report-gaps"><h3>高频差距</h3><ul>{report.top_gaps.map((gap) => <li key={gap}>{gap}</li>)}</ul></section>
        <div className="report-details">
          {session.diagnoses.map((item, index) => (
            <div key={index}><h3>第 {index + 1} 题</h3><p>{session.questions[index]}</p><DiagnosisCard result={item} compact /></div>
          ))}
        </div>
        <button className="secondary-button no-print" onClick={() => { setSession(null); setReport(null); }}>再进行一轮</button>
      </div>
    );
  }

  return (
    <div className="mock-session">
      <div className="mock-progress">
        <span>模拟面试进行中</span>
        <div><i style={{ width: `${(session.progress.answered / session.progress.total) * 100}%` }} /></div>
        <strong>{session.progress.answered + 1} / {session.progress.total}</strong>
      </div>
      <section className="question-stage">
        <div className="interviewer-orb"><Mic2 size={25} /><i /><i /></div>
        <span>AI 面试官正在提问 · {session.interview_type === "job" ? "JD 定向" : "简历深挖"}{session.current_focus?.adaptive === "true" ? " · 自适应追问" : ""}</span>
        <h2>{session.current_question}</h2>
        <button
          className="voice-replay"
          onClick={() => {
            if (session.current_question) {
              void speak(session.current_question, models?.tts);
            }
          }}
        >
          <Volume2 size={17} />重新朗读题目
        </button>
      </section>
      {session.latest_diagnosis && <DiagnosisCard result={session.latest_diagnosis} compact />}
      <form className="mock-answer panel" onSubmit={(event) => void submit(event)}>
        <label>你的回答<textarea value={answer} onChange={(event) => setAnswer(event.target.value)} rows={6} placeholder="用 STAR 结构回答，说明个人行动、取舍与结果……" /></label>
        <AudioInput
          asr={models?.asr}
          onText={(text) => setAnswer((current) => `${current}${current ? "\n" : ""}${text}`)}
          disabled={loading}
        />
        <div className="mock-submit">
          <span>{answer.length} 字</span>
          <button className="primary-button" disabled={loading || !answer.trim()}>
            {loading ? <LoaderCircle className="spin" size={18} /> : <ArrowRight size={18} />}
            提交并进入下一题
          </button>
        </div>
        {error && <p className="form-error">{error}</p>}
      </form>
    </div>
  );
}
