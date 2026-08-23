"use client";

import { FormEvent, useEffect, useState } from "react";
import {
  BookOpenCheck,
  Database,
  FilePlus2,
  LoaderCircle,
  Search,
  ShieldCheck,
} from "lucide-react";
import { api } from "@/lib/api";
import type { Candidate, Evidence } from "@/types";

type Chunk = { id: string; source: string; title: string; position: number; content: string };

export function KnowledgeView({ candidate }: { candidate: Candidate }) {
  const [chunks, setChunks] = useState<Chunk[]>([]);
  const [results, setResults] = useState<Evidence[] | null>(null);
  const [query, setQuery] = useState("");
  const [title, setTitle] = useState("面试补充材料");
  const [content, setContent] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  async function load() {
    setLoading(true);
    try {
      const data = await api<{ items: Chunk[] }>(`/api/candidates/${candidate.id}/knowledge`);
      setChunks(data.items);
      setError("");
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { void load(); }, [candidate.id]);

  async function search(event: FormEvent) {
    event.preventDefault();
    if (!query.trim()) return;
    const data = await api<{ items: Evidence[] }>(`/api/candidates/${candidate.id}/knowledge/search`, {
      method: "POST",
      body: JSON.stringify({ query, limit: 8 }),
    });
    setResults(data.items);
  }

  async function add(event: FormEvent) {
    event.preventDefault();
    if (content.trim().length < 10) return;
    try {
      await api(`/api/candidates/${candidate.id}/knowledge/documents`, {
        method: "POST",
        body: JSON.stringify({ title, content }),
      });
      setContent("");
      await load();
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "添加失败");
    }
  }

  return (
    <div className="analysis-page">
      <div className="page-heading">
        <div><span className="eyebrow">RESUME RAG</span><h2>候选人知识库</h2><p>每位候选人只有一个隔离知识库，回答中的证据均来自这里。</p></div>
        <span className="isolation-badge"><ShieldCheck size={16} />单候选人隔离检索</span>
      </div>
      <div className="knowledge-stats">
        <div><Database size={21} /><strong>{chunks.length}</strong><span>知识片段</span></div>
        <div><BookOpenCheck size={21} /><strong>{chunks.filter((item) => item.source === "resume").length}</strong><span>简历原文</span></div>
        <div><FilePlus2 size={21} /><strong>{chunks.filter((item) => item.source !== "resume").length}</strong><span>补充材料</span></div>
      </div>
      <form className="knowledge-search" onSubmit={(event) => void search(event)}>
        <Search size={19} />
        <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="测试检索：输入项目名、技术或指标……" />
        <button>检索证据</button>
      </form>
      {results && (
        <section className="search-results panel">
          <h3>“{query}” 命中的 {results.length} 个片段</h3>
          {results.map((item) => <article key={item.id}><div><strong>{item.title}</strong><span>{item.source === "resume" ? "原始简历" : "补充材料"} · {Math.round(item.score * 100)}%</span></div><p>{item.content}</p></article>)}
        </section>
      )}
      <div className="knowledge-layout">
        <section className="panel chunk-list">
          <h3>全部知识片段</h3>
          {loading ? <div className="view-loading"><LoaderCircle className="spin" />正在加载…</div> : chunks.map((item) => <details key={item.id}><summary><span>{item.position + 1}</span><strong>{item.title}</strong><small>{item.source === "resume" ? "简历" : "补充"}</small></summary><p>{item.content}</p></details>)}
        </section>
        <form className="panel add-knowledge" onSubmit={(event) => void add(event)}>
          <h3><FilePlus2 size={18} />添加补充材料</h3>
          <p>例如作品说明、项目复盘或证明材料。内容会进入同一个候选人知识库。</p>
          <label>材料标题<input value={title} onChange={(event) => setTitle(event.target.value)} /></label>
          <label>正文<textarea value={content} onChange={(event) => setContent(event.target.value)} rows={10} placeholder="粘贴真实补充材料……" /></label>
          <button className="primary-button" disabled={content.trim().length < 10}>切分并加入知识库</button>
          {error && <p className="form-error">{error}</p>}
        </form>
      </div>
    </div>
  );
}
