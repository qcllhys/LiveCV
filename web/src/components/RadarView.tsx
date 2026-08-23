"use client";

import { useEffect, useState } from "react";
import { ArrowUpRight, History, LoaderCircle, Route } from "lucide-react";
import { api } from "@/lib/api";
import type { Candidate } from "@/types";

type Dimension = { name: string; score: number; sample_count: number };
type Radar = {
  dimensions: Dimension[];
  learning_path: Array<{ dimension: string; priority: number; action: string }>;
  history: Array<{ dimension: string; score: number; created_at: string; gaps: string[] }>;
};

function points(values: number[], radius: number): string {
  return values
    .map((value, index) => {
      const angle = -Math.PI / 2 + (index * Math.PI * 2) / values.length;
      const scaled = radius * (value / 100);
      return `${150 + Math.cos(angle) * scaled},${150 + Math.sin(angle) * scaled}`;
    })
    .join(" ");
}

function RadarChart({ dimensions }: { dimensions: Dimension[] }) {
  const rings = [20, 40, 60, 80, 100];
  return (
    <svg className="radar-chart" viewBox="0 0 300 300" role="img" aria-label="七维能力雷达图">
      {rings.map((ring) => <polygon key={ring} points={points(dimensions.map(() => ring), 112)} className="radar-ring" />)}
      {dimensions.map((item, index) => {
        const angle = -Math.PI / 2 + (index * Math.PI * 2) / dimensions.length;
        const x = 150 + Math.cos(angle) * 112;
        const y = 150 + Math.sin(angle) * 112;
        const labelX = 150 + Math.cos(angle) * 137;
        const labelY = 150 + Math.sin(angle) * 137;
        return <g key={item.name}><line x1="150" y1="150" x2={x} y2={y} className="radar-axis" /><text x={labelX} y={labelY} textAnchor="middle">{item.name}</text></g>;
      })}
      <polygon points={points(dimensions.map((item) => item.score), 112)} className="radar-value" />
      {dimensions.map((item, index) => {
        const angle = -Math.PI / 2 + (index * Math.PI * 2) / dimensions.length;
        const scaled = 112 * (item.score / 100);
        return <circle key={item.name} cx={150 + Math.cos(angle) * scaled} cy={150 + Math.sin(angle) * scaled} r="4" className="radar-dot" />;
      })}
    </svg>
  );
}

export function RadarView({ candidate }: { candidate: Candidate }) {
  const [data, setData] = useState<Radar | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api<Radar>(`/api/candidates/${candidate.id}/radar`).then(setData).catch((error: Error) => setError(error.message));
  }, [candidate.id]);
  if (!data) return <div className="view-loading">{error || <><LoaderCircle className="spin" />正在汇总诊断历史…</>}</div>;

  return (
    <div className="analysis-page">
      <div className="page-heading"><div><span className="eyebrow">ABILITY MAP</span><h2>七维能力雷达</h2><p>每次回答诊断都会沉淀到这里，形成能力趋势和下一步学习路径。</p></div></div>
      <div className="radar-layout">
        <section className="panel radar-panel"><RadarChart dimensions={data.dimensions} /></section>
        <section className="panel dimension-panel">
          <h3>能力分布</h3>
          {data.dimensions.map((item) => (
            <div className="dimension-row" key={item.name}><span>{item.name}</span><i><b style={{ width: `${item.score}%` }} /></i><strong>{item.score}</strong><small>{item.sample_count ? `${item.sample_count} 次诊断` : "待练习"}</small></div>
          ))}
        </section>
      </div>
      <section className="learning-path panel">
        <h3><Route size={19} />推荐学习路径</h3>
        <div>{data.learning_path.map((item) => <article key={item.dimension}><span>优先级 {item.priority}</span><h4>{item.dimension}<ArrowUpRight size={16} /></h4><p>{item.action}</p></article>)}</div>
      </section>
      <section className="history-panel panel">
        <h3><History size={19} />最近诊断</h3>
        {data.history.length ? data.history.slice().reverse().slice(0, 10).map((item, index) => <div key={`${item.created_at}-${index}`}><span>{new Date(item.created_at).toLocaleDateString("zh-CN")}</span><strong>{item.dimension}</strong><b>{item.score}</b><p>{item.gaps[0] || "暂无明显差距"}</p></div>) : <p className="empty-copy">还没有诊断历史。先完成一次“回答诊断”或“模拟面试”，雷达会自动更新。</p>}
      </section>
    </div>
  );
}
