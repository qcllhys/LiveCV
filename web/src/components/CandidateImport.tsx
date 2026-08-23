"use client";

import { FormEvent, useState } from "react";
import {
  ArrowRight,
  CheckCircle2,
  FileText,
  LoaderCircle,
  UploadCloud,
  X,
} from "lucide-react";
import { api } from "@/lib/api";
import type { Candidate } from "@/types";

type Props = {
  onCreated: (candidate: Candidate) => void | Promise<void>;
  onCancel?: () => void;
  cancelLabel?: string;
};

export function CandidateImport({ onCreated, onCancel, cancelLabel }: Props) {
  const [name, setName] = useState("");
  const [role, setRole] = useState("");
  const [resume, setResume] = useState("");
  const [jd, setJd] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [dragging, setDragging] = useState(false);

  function selectFile(selected: File | null) {
    if (!selected) {
      setFile(null);
      return;
    }
    const extension = selected.name.split(".").pop()?.toLocaleLowerCase();
    if (!extension || !["pdf", "docx", "txt", "md"].includes(extension)) {
      setError("文件格式不支持，请选择 PDF、DOCX、TXT 或 Markdown。");
      return;
    }
    if (selected.size > 10 * 1024 * 1024) {
      setError("简历文件不能超过 10 MB。");
      return;
    }
    setFile(selected);
    setError("");
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!file && resume.trim().length < 20) {
      setError("请上传简历，或粘贴至少 20 个字符的简历正文。");
      return;
    }
    setLoading(true);
    setError("");
    try {
      let candidate: Candidate;
      if (file) {
        const form = new FormData();
        form.append("file", file);
        form.append("name", name);
        form.append("target_role", role);
        form.append("jd_text", jd);
        candidate = await api<Candidate>("/api/candidates/import", {
          method: "POST",
          body: form,
        });
      } else {
        candidate = await api<Candidate>("/api/candidates", {
          method: "POST",
          body: JSON.stringify({
            name,
            target_role: role,
            resume_text: resume,
            jd_text: jd,
          }),
        });
      }
      await onCreated(candidate);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "导入失败");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="import-page">
      <div className="import-intro">
        <span className="eyebrow">CONVERSATIONAL RESUME</span>
        <h1>让简历自己接受面试</h1>
        <p>
          导入一份真实简历，LiveCV 会生成候选人 Agent 和独立 RAG
          知识库。你扮演面试官，随时追问项目细节、技术取舍和个人贡献。
        </p>
        <div className="feature-line">
          <span><CheckCircle2 size={16} />严格依据简历</span>
          <span><CheckCircle2 size={16} />证据可回溯</span>
          <span><CheckCircle2 size={16} />文字与语音对话</span>
        </div>
      </div>

      <form className="import-card" onSubmit={submit}>
        <div className="step-title"><span>01</span><div><strong>候选人身份</strong><small>留空姓名时会尝试从简历识别</small></div></div>
        <div className="two-columns">
          <label>
            姓名
            <input value={name} onChange={(e) => setName(e.target.value)} placeholder="例如：张三" />
          </label>
          <label>
            目标岗位
            <input value={role} onChange={(e) => setRole(e.target.value)} placeholder="例如：AI 应用开发工程师" />
          </label>
        </div>

        <div className="step-title"><span>02</span><div><strong>导入简历</strong><small>支持 PDF、DOCX、TXT、Markdown，最大 10 MB</small></div></div>
        <div
          className={`file-drop ${file ? "has-file" : ""} ${dragging ? "dragging" : ""}`}
          onDragOver={(event) => {
            event.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(event) => {
            event.preventDefault();
            setDragging(false);
            selectFile(event.dataTransfer.files?.[0] || null);
          }}
        >
          <label className="file-drop-main">
            <input
              type="file"
              accept=".pdf,.docx,.txt,.md"
              onChange={(event) => selectFile(event.target.files?.[0] || null)}
            />
            {file ? <FileText size={28} /> : <UploadCloud size={30} />}
            <strong>{file ? file.name : dragging ? "松开即可导入" : "点击或拖入简历文件"}</strong>
            <span>
              {file
                ? `${Math.ceil(file.size / 1024)} KB · 文件模式`
                : "支持 PDF、DOCX、TXT、Markdown"}
            </span>
          </label>
          {file && (
            <button
              type="button"
              className="file-remove"
              onClick={() => setFile(null)}
              aria-label="移除已选文件"
            >
              <X size={14} />移除
            </button>
          )}
        </div>
        <div className="resume-paste-wrap">
          <textarea
            className="resume-paste"
            value={resume}
            onChange={(e) => setResume(e.target.value)}
            disabled={Boolean(file)}
            placeholder="或者在这里粘贴简历全文……"
            rows={6}
          />
          <span>{file ? "移除文件后可粘贴文本" : `${resume.length} 字`}</span>
        </div>

        <details className="optional-jd">
          <summary>同时添加目标 JD（可选）</summary>
          <textarea
            value={jd}
            onChange={(e) => setJd(e.target.value)}
            placeholder="粘贴职位描述，稍后可直接进行 JD 匹配……"
            rows={4}
          />
        </details>
        {error && <p className="form-error">{error}</p>}
        <div className="import-actions">
          {onCancel && (
            <button
              className="secondary-button"
              type="button"
              disabled={loading}
              onClick={onCancel}
            >
              {cancelLabel || "返回当前候选人"}
            </button>
          )}
          <button className="primary-button import-submit" disabled={loading}>
            {loading ? <LoaderCircle className="spin" size={18} /> : <ArrowRight size={18} />}
            {loading ? "正在解析并建立知识库…" : "生成候选人 Agent"}
          </button>
        </div>
      </form>
    </div>
  );
}
