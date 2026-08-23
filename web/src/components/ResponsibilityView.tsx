"use client";

import { useEffect, useState } from "react";
import {
  Bot,
  CheckCircle2,
  Fingerprint,
  GitBranch,
  KeyRound,
  LoaderCircle,
  ShieldCheck,
} from "lucide-react";
import { api } from "@/lib/api";
import type { AgentBinding, Candidate } from "@/types";

type Report = {
  work_order: { id: string; title: string; risk_level: string; status: string };
  responsibility: {
    accountable_principal: { id: string; display_name: string; basis: string };
  };
  delegation_chain: Array<{
    mandate_id: string;
    parent_id: string | null;
    issuer_agent_id: string;
    subject_agent_id: string;
    depth: number;
    capabilities: string[];
  }>;
  events: Array<{ sequence: number; event_hash: string; event: { event_type: string; occurred_at: string } }>;
  audit_integrity: { valid: boolean; event_count: number; head_hash: string };
};

export function ResponsibilityView({ candidate }: { candidate: Candidate }) {
  const [agents, setAgents] = useState<AgentBinding[]>([]);
  const [reports, setReports] = useState<Record<string, Report>>({});
  const [integrity, setIntegrity] = useState<{ valid: boolean; event_count: number; head_hash: string } | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const result = await api<{ items: AgentBinding[] }>(`/api/responsibility/entities/candidate/${candidate.id}`);
        const values = await Promise.all(result.items.map(async (item) => [item.work_order_id, await api<Report>(`/api/responsibility/work-orders/${item.work_order_id}`)] as const));
        const verified = await api<{ valid: boolean; event_count: number; head_hash: string }>("/api/responsibility/audit/verify");
        if (active) {
          setAgents(result.items);
          setReports(Object.fromEntries(values));
          setIntegrity(verified);
        }
      } catch (requestError) {
        if (active) setError(requestError instanceof Error ? requestError.message : "责任记录读取失败");
      }
    }
    void load();
    return () => { active = false; };
  }, [candidate.id]);

  if (error) return <div className="analysis-page"><p className="form-error">{error}</p></div>;
  if (!integrity) return <div className="view-loading"><LoaderCircle className="spin" size={20} />正在验证责任链…</div>;

  return (
    <div className="analysis-page responsibility-page">
      <div className="page-heading">
        <div><span className="eyebrow">AGENT ACCOUNTABILITY</span><h2>Agent 责任与授权</h2><p>回答“谁批准、谁委派、谁执行、记录是否被修改”。</p></div>
        <span className={`integrity-badge ${integrity.valid ? "valid" : "invalid"}`}><ShieldCheck size={17} />{integrity.valid ? "哈希链完整" : "审计链异常"}</span>
      </div>
      <section className="responsibility-summary panel">
        <div><Fingerprint size={20} /><span>审计事件<strong>{integrity.event_count}</strong></span></div>
        <div><GitBranch size={20} /><span>候选人 Agent<strong>{agents.length}</strong></span></div>
        <div><KeyRound size={20} /><span>当前链头<strong>{integrity.head_hash.slice(0, 14)}…</strong></span></div>
      </section>
      {agents.map((binding) => {
        const report = reports[binding.work_order_id];
        return (
          <section className="agent-account panel" key={binding.binding_id}>
            <header><span><Bot size={22} /></span><div><h3>{binding.agent.name}</h3><p>{binding.agent.model_fingerprint}</p></div><b>{binding.agent.status}</b></header>
            <div className="agent-account-grid">
              <div><small>责任人</small><strong>{report?.responsibility.accountable_principal.display_name || "本机用户"}</strong><p>批准根工作单及最大权限范围</p></div>
              <div><small>工作单</small><strong>{binding.work_order_id.slice(0, 22)}…</strong><p>风险级别：{report?.work_order.risk_level || "low"}</p></div>
              <div><small>执行 Agent</small><strong>{binding.agent.id.slice(0, 22)}…</strong><p>以独立密钥证明每次操作</p></div>
            </div>
            <div className="capability-list"><small>授权能力</small>{binding.capabilities.map((item) => <code key={item}>{item}</code>)}</div>
            {report && <div className="delegation-timeline">{report.delegation_chain.map((item, index) => <div key={item.mandate_id}><span>{index + 1}</span><p><strong>{item.depth === 0 ? "根 Agent 获得工作授权" : "收窄委派给候选人 Agent"}</strong><small>{item.capabilities.join(" · ")}</small></p><CheckCircle2 size={16} /></div>)}</div>}
            <footer><span>Mandate {binding.mandate_id.slice(0, 18)}…</span><span>{report?.events.length || 0} 条留证事件</span><span>令牌与密钥不会发送到浏览器</span></footer>
          </section>
        );
      })}
    </div>
  );
}
