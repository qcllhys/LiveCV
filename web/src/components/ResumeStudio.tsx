"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Bot,
  CheckCircle2,
  FileText,
  LoaderCircle,
  Send,
  ShieldCheck,
  Sparkles,
  UserRound,
} from "lucide-react";
import { api } from "@/lib/api";
import type { Candidate, ResumeDraft } from "@/types";

type Props = {
  onCreated: (candidate: Candidate) => void | Promise<void>;
  onCancel?: () => void;
};

export function ResumeStudio({ onCreated, onCancel }: Props) {
  const [draft, setDraft] = useState<ResumeDraft | null>(null);
  const [name, setName] = useState("");
  const [role, setRole] = useState("");
  const [seed, setSeed] = useState("");
  const [message, setMessage] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const messageEnd = useRef<HTMLDivElement>(null);

  useEffect(() => {
    messageEnd.current?.scrollIntoView({ behavior: "smooth" });
  }, [draft?.messages.length]);

  async function begin(event: FormEvent) {
    event.preventDefault();
    setLoading(true);
    setError("");
    try {
      setDraft(
        await api<ResumeDraft>("/api/resume-drafts", {
          method: "POST",
          body: JSON.stringify({ name, target_role: role, seed_text: seed }),
        }),
      );
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "创建草稿失败");
    } finally {
      setLoading(false);
    }
  }

  async function send(event: FormEvent) {
    event.preventDefault();
    if (!draft || !message.trim()) return;
    const content = message.trim();
    setMessage("");
    setLoading(true);
    setError("");
    try {
      setDraft(
        await api<ResumeDraft>(`/api/resume-drafts/${draft.id}/messages`, {
          method: "POST",
          body: JSON.stringify({ content }),
        }),
      );
    } catch (requestError) {
      setMessage(content);
      setError(requestError instanceof Error ? requestError.message : "发送失败");
    } finally {
      setLoading(false);
    }
  }

  async function finalize() {
    if (!draft) return;
    setLoading(true);
    setError("");
    try {
      const result = await api<{ candidate: Candidate }>(
        `/api/resume-drafts/${draft.id}/finalize`,
        { method: "POST" },
      );
      await onCreated(result.candidate);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "生成失败");
    } finally {
      setLoading(false);
    }
  }

  if (!draft) {
    return (
      <div className="studio-onboarding">
        <section className="studio-pitch">
          <span className="eyebrow">RESUME COPILOT · V1.3</span>
          <h1>
            <span className="studio-title-line">不用会写简历，</span>
            <span className="studio-title-line">把经历讲给 <em>AI</em> 听</span>
          </h1>
          <p>AI 会逐步追问真实经历、职责、技术取舍与结果，边聊边生成简历。完成后自动建立独立 RAG 库和候选人子 Agent。</p>
          <div className="studio-guarantees">
            <span><ShieldCheck size={17} />不补写你没说过的经历</span>
            <span><Bot size={17} />自动生成候选人 Agent</span>
            <span><FileText size={17} />同步生成可检索知识库</span>
          </div>
        </section>
        <form className="studio-setup panel" onSubmit={begin}>
          <div className="studio-setup-head">
            <span><Sparkles size={20} /></span>
            <div><h2>开始一份新简历</h2><p>只需简单设置，其他信息由 AI 带着你补齐</p></div>
          </div>
          <div className="two-columns">
            <label>姓名（可稍后补充）<input value={name} onChange={(event) => setName(event.target.value)} placeholder="例如：张三" /></label>
            <label>目标岗位<input value={role} onChange={(event) => setRole(event.target.value)} placeholder="例如：后端开发工程师" /></label>
          </div>
          <label>已有简历或零散素材（可选）
            <textarea value={seed} onChange={(event) => setSeed(event.target.value)} rows={8} placeholder="可以粘贴旧简历、项目笔记；没有就留空，AI 会从头提问……" />
          </label>
          {error && <p className="form-error">{error}</p>}
          <div className="studio-setup-actions">
            {onCancel && <button type="button" className="secondary-button" onClick={onCancel}><ArrowLeft size={16} />返回</button>}
            <button className="primary-button" disabled={loading}>
              {loading ? <LoaderCircle className="spin" size={18} /> : <ArrowRight size={18} />}
              开始和 AI 共创简历
            </button>
          </div>
        </form>
      </div>
    );
  }

  const percent = Math.min(100, Math.round((draft.progress.answered / draft.progress.total) * 100));
  return (
    <div className="studio-workspace">
      <header className="studio-header">
        <div>
          {onCancel && <button className="studio-back" onClick={onCancel}><ArrowLeft size={16} />退出工作台</button>}
          <h1>{draft.profile.name as string || draft.name || "未命名简历"}</h1>
          <p>{draft.profile.target_role as string || draft.target_role || "目标岗位待确认"}</p>
        </div>
        <div className="studio-progress"><span>信息采集 {percent}%</span><div><i style={{ width: `${percent}%` }} /></div></div>
        <button className="primary-button" onClick={() => void finalize()} disabled={loading || !draft.ready_to_finalize} title={!draft.ready_to_finalize ? "至少完成三组信息后生成" : ""}>
          {loading ? <LoaderCircle className="spin" size={17} /> : <CheckCircle2 size={17} />}
          生成候选人 Agent
        </button>
      </header>
      <div className="studio-columns">
        <section className="studio-chat">
          <div className="studio-messages">
            {draft.messages.map((item) => (
              <article key={item.id} className={`studio-message ${item.role}`}>
                <span>{item.role === "assistant" ? <Bot size={17} /> : <UserRound size={17} />}</span>
                <div><strong>{item.role === "assistant" ? "简历撰写 Agent" : "你"}</strong><p>{item.content}</p></div>
              </article>
            ))}
            {loading && <article className="studio-message assistant"><span><Bot size={17} /></span><div><strong>简历撰写 Agent</strong><p className="studio-thinking"><i /><i /><i /></p></div></article>}
            <div ref={messageEnd} />
          </div>
          <form className="studio-composer" onSubmit={send}>
            <textarea value={message} onChange={(event) => setMessage(event.target.value)} rows={4} placeholder="像聊天一样回答，细节越真实越好……" disabled={loading} onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }} />
            <div><span>Enter 发送 · Shift + Enter 换行</span><button className="send-button" disabled={loading || !message.trim()}><Send size={16} />发送</button></div>
            {error && <p className="form-error">{error}</p>}
          </form>
        </section>
        <aside className="studio-preview">
          <div className="studio-preview-head"><div><FileText size={17} /><strong>实时简历草稿</strong></div><span>自动保存</span></div>
          <pre>{draft.resume_markdown || "回答第一组问题后，简历会在这里实时生成。"}</pre>
          <div className="studio-trust"><ShieldCheck size={16} /><p><strong>责任链已启用</strong>本次生成由独立简历撰写 Agent 执行，输入、授权和输出摘要均可追溯。</p></div>
        </aside>
      </div>
    </div>
  );
}
