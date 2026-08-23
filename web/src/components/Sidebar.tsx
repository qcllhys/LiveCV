"use client";

import { useMemo, useState } from "react";
import {
  Bot,
  ChevronRight,
  FileText,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Search,
  Settings2,
  Sparkles,
  UserRound,
  X,
} from "lucide-react";
import type { Candidate, ModelKind, ModelSettings } from "@/types";

type Props = {
  candidates: Candidate[];
  activeId: string | null;
  open: boolean;
  collapsed: boolean;
  models: ModelSettings | null;
  onSelect: (id: string) => void;
  onCreate: () => void;
  onStudio: () => void;
  onClose: () => void;
  onToggleCollapse: () => void;
  onOpenModels: () => void;
};

export function Sidebar({
  candidates,
  activeId,
  open,
  collapsed,
  models,
  onSelect,
  onCreate,
  onStudio,
  onClose,
  onToggleCollapse,
  onOpenModels,
}: Props) {
  const [query, setQuery] = useState("");
  const visibleCandidates = useMemo(() => {
    const keyword = query.trim().toLocaleLowerCase();
    if (!keyword) return candidates;
    return candidates.filter((candidate) =>
      [
        candidate.name,
        candidate.target_role,
        ...(candidate.profile.skills || []),
      ]
        .join(" ")
        .toLocaleLowerCase()
        .includes(keyword),
    );
  }, [candidates, query]);

  return (
    <>
      {open && (
        <button className="sidebar-backdrop" onClick={onClose} aria-label="关闭" />
      )}
      <aside
        className={`sidebar ${open ? "sidebar-open" : ""} ${collapsed ? "collapsed" : ""}`}
      >
        <div className="brand">
          <div className="brand-mark">
            <FileText size={22} />
            <span className="pulse-dot" />
          </div>
          <div>
            <strong>LiveCV <sup>1.3</sup></strong>
            <span>AI 简历与面试工作台</span>
          </div>
          <button
            className="sidebar-collapse"
            onClick={onToggleCollapse}
            title={collapsed ? "展开侧边栏" : "收起侧边栏"}
            aria-label={collapsed ? "展开侧边栏" : "收起侧边栏"}
          >
            {collapsed ? <PanelLeftOpen size={18} /> : <PanelLeftClose size={18} />}
          </button>
          <button className="sidebar-close" onClick={onClose} aria-label="关闭">
            <X size={20} />
          </button>
        </div>

        <div className="sidebar-create-actions">
          <button className="new-candidate" onClick={onStudio} title="和 AI 对话生成简历">
            <Sparkles size={18} />
            <span>AI 对话生成简历</span>
          </button>
          <button className="import-candidate" onClick={onCreate} title="导入已有简历">
            <Plus size={16} />
            <span>导入已有简历</span>
          </button>
        </div>

        <div className="sidebar-label sidebar-label-row">
          <span>候选人 Agents</span>
          <b>
            {query.trim()
              ? `${visibleCandidates.length}/${candidates.length}`
              : candidates.length}
          </b>
        </div>
        <label className="candidate-search">
          <Search size={15} />
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="搜索姓名、岗位或技能"
            aria-label="搜索候选人"
          />
          {query && (
            <button onClick={() => setQuery("")} aria-label="清空搜索">
              <X size={14} />
            </button>
          )}
        </label>
        <div className="candidate-list">
          {candidates.length === 0 && (
            <div className="empty-list">
              <UserRound size={22} />
              <p>尚未导入候选人</p>
            </div>
          )}
          {candidates.length > 0 && visibleCandidates.length === 0 && (
            <div className="empty-list search-empty">
              <Search size={19} />
              <p>没有匹配的候选人</p>
            </div>
          )}
          {visibleCandidates.map((candidate) => (
            <button
              key={candidate.id}
              className={`candidate-item ${candidate.id === activeId ? "active" : ""}`}
              onClick={() => onSelect(candidate.id)}
              title={`${candidate.name} · ${candidate.target_role || "待设定目标岗位"}`}
            >
              <span className="avatar">{candidate.name.slice(0, 1).toUpperCase()}</span>
              <span className="candidate-copy">
                <strong>{candidate.name}</strong>
                <small>{candidate.target_role || "待设定目标岗位"}</small>
              </span>
              <ChevronRight size={16} />
            </button>
          ))}
        </div>

        <button
          className="model-control"
          onClick={onOpenModels}
          title="打开模型控制台（Ctrl/⌘ + ,）"
        >
          <div className="model-control-title">
            <span><Settings2 size={15} />模型控制台</span>
            <ChevronRight size={15} />
          </div>
          <div className="model-control-services">
            {(["llm", "asr", "tts"] as ModelKind[]).map((kind) => (
              <span key={kind}>
                <b>{kind.toUpperCase()}</b>
                <small>{models?.status[kind].label || "读取中…"}</small>
                <i className={models?.status[kind].configured ? "ready" : ""} />
              </span>
            ))}
          </div>
        </button>

        <div className="sidebar-flow">
          <div className="sidebar-label">产品主线</div>
          <div><span>1</span><p>对话生成 / 导入简历</p></div>
          <div><span>2</span><p>自动建立 RAG 知识库</p></div>
          <div><span>3</span><p>像面试官一样实时拷问</p></div>
        </div>
        <div className="local-badge">
          <Bot size={17} />
          <div>
            <strong>本地可运行</strong>
            <span>零 Key 也可完成核心流程</span>
          </div>
          <Sparkles size={15} />
        </div>
      </aside>
    </>
  );
}
