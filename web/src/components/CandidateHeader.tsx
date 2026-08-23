"use client";

import {
  AudioLines,
  BarChart3,
  BrainCircuit,
  Database,
  FileCheck2,
  MessagesSquare,
  ScanSearch,
  Settings2,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import type { Candidate, ModelSettings, TabId } from "@/types";

const tabs: Array<{ id: TabId; label: string; icon: typeof MessagesSquare }> = [
  { id: "chat", label: "对话拷问", icon: MessagesSquare },
  { id: "mock", label: "模拟面试", icon: AudioLines },
  { id: "diagnosis", label: "回答诊断", icon: BrainCircuit },
  { id: "resume", label: "简历体检", icon: FileCheck2 },
  { id: "jd", label: "JD 匹配", icon: ScanSearch },
  { id: "radar", label: "能力雷达", icon: BarChart3 },
  { id: "knowledge", label: "知识库", icon: Database },
  { id: "responsibility", label: "责任链", icon: ShieldCheck },
];

type Props = {
  candidate: Candidate;
  tab: TabId;
  models: ModelSettings | null;
  onTabChange: (tab: TabId) => void;
  onOpenModels: () => void;
  onDelete: () => void;
};

export function CandidateHeader({
  candidate,
  tab,
  models,
  onTabChange,
  onOpenModels,
  onDelete,
}: Props) {
  const llm = models?.status.llm;
  return (
    <header className="candidate-header">
      <div className="candidate-header-main">
        <div className="candidate-title">
          <span className="large-avatar">{candidate.name.slice(0, 1)}</span>
          <div>
            <div className="title-line">
              <h1>{candidate.name}</h1>
              <span className="rag-ready">
                <ShieldCheck size={14} />RAG 已就绪
              </span>
            </div>
            <p>
              {candidate.target_role || "未设定目标岗位"}
              <span>·</span>
              {candidate.chunk_count} 个知识片段
              <span>·</span>
              {candidate.profile.skills?.slice(0, 4).join(" / ") || "等待识别技能"}
            </p>
          </div>
        </div>
        <div className="candidate-actions">
          <button className="active-model-button" onClick={onOpenModels}>
            <span className={llm?.local ? "local" : "remote"} />
            <div>
              <small>当前 LLM</small>
              <strong>{llm?.label || "读取模型状态…"}</strong>
            </div>
            <Settings2 size={16} />
          </button>
          <button
            className="icon-button danger"
            onClick={onDelete}
            title="删除候选人"
            aria-label={`删除候选人 ${candidate.name}`}
          >
            <Trash2 size={17} />
          </button>
        </div>
      </div>
      <nav className="candidate-tabs" aria-label="候选人功能">
        {tabs.map((item) => {
          const Icon = item.icon;
          return (
            <button
              key={item.id}
              className={tab === item.id ? "active" : ""}
              onClick={() => onTabChange(item.id)}
              aria-current={tab === item.id ? "page" : undefined}
              title={item.label}
            >
              <Icon size={17} />
              {item.label}
            </button>
          );
        })}
      </nav>
    </header>
  );
}
