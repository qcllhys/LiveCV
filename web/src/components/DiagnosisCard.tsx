import { CheckCircle2, Lightbulb, ListChecks, TriangleAlert } from "lucide-react";
import type { Diagnosis } from "@/types";

export function DiagnosisCard({ result, compact = false }: { result: Diagnosis; compact?: boolean }) {
  return (
    <section className={`diagnosis-card ${compact ? "compact" : ""}`}>
      <div className="score-summary">
        <div className="score-circle" style={{ "--score": `${result.score * 3.6}deg` } as React.CSSProperties}>
          <div><strong>{result.score}</strong><span>/ 100</span></div>
        </div>
        <div>
          <span className="eyebrow">即时诊断</span>
          <h3>{result.dimension}</h3>
          <p>{result.score >= 80 ? "表达扎实，可以继续接受压力追问。" : "有明确提升空间，按建议重组后再练一次。"}</p>
        </div>
      </div>
      <div className="subscore-grid">
        {Object.entries(result.subscores).map(([name, score]) => (
          <div key={name}><span>{name}</span><strong>{score}</strong><i><b style={{ width: `${score * 5}%` }} /></i></div>
        ))}
      </div>
      <div className="diagnosis-columns">
        <div>
          <h4><TriangleAlert size={17} />主要差距</h4>
          <ul>{result.gaps.map((item) => <li key={item}>{item}</li>)}</ul>
        </div>
        <div>
          <h4><Lightbulb size={17} />改进建议</h4>
          <ul>{result.suggestions.map((item) => <li key={item}>{item}</li>)}</ul>
        </div>
      </div>
      {!compact && (
        <>
          <div className="outline-box">
            <h4><ListChecks size={17} />推荐回答结构</h4>
            <ol>{result.improved_outline.map((item) => <li key={item}>{item}</li>)}</ol>
          </div>
          <details className="trace-panel">
            <summary>查看分析过程（可核查步骤）</summary>
            {result.analysis_trace.map((item, index) => (
              <div key={item}><span>{index + 1}</span><CheckCircle2 size={15} /><p>{item}</p></div>
            ))}
          </details>
        </>
      )}
    </section>
  );
}
