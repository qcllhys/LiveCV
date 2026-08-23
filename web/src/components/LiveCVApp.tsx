"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  LoaderCircle,
  Menu,
  X,
} from "lucide-react";
import {
  deleteCandidate,
  loadCandidates,
  loadModelSettings,
} from "@/lib/api";
import type { Candidate, ModelSettings, TabId } from "@/types";
import { CandidateHeader } from "./CandidateHeader";
import { CandidateImport } from "./CandidateImport";
import { ChatView } from "./ChatView";
import { ConfirmDialog } from "./ConfirmDialog";
import { DiagnosisView } from "./DiagnosisView";
import { JdMatchView } from "./JdMatchView";
import { KnowledgeView } from "./KnowledgeView";
import { MockInterviewView } from "./MockInterviewView";
import { ModelSettingsModal } from "./ModelSettingsModal";
import { RadarView } from "./RadarView";
import { ResponsibilityView } from "./ResponsibilityView";
import { ResumeAnalysisView } from "./ResumeAnalysisView";
import { ResumeStudio } from "./ResumeStudio";
import { Sidebar } from "./Sidebar";

const validTabs = new Set<TabId>([
  "chat",
  "mock",
  "diagnosis",
  "resume",
  "jd",
  "radar",
  "knowledge",
  "responsibility",
]);

type CreationMode = "studio" | "import" | null;

function rememberedTab(candidateId: string): TabId | null {
  if (typeof window === "undefined") return null;
  const saved = window.localStorage.getItem(`livecv:tab:${candidateId}`);
  return saved && validTabs.has(saved as TabId) ? (saved as TabId) : null;
}

export function LiveCVApp() {
  const candidateIdRef = useRef<string | null>(null);
  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [candidateId, setCandidateId] = useState<string | null>(null);
  const [tab, setTab] = useState<TabId>("chat");
  const [creating, setCreating] = useState<CreationMode>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [modelError, setModelError] = useState("");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [modelSettings, setModelSettings] = useState<ModelSettings | null>(null);
  const [modelSettingsOpen, setModelSettingsOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<Candidate | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [notice, setNotice] = useState("");

  const refresh = useCallback(async (selectId?: string) => {
    try {
      const items = await loadCandidates();
      setCandidates(items);
      const stored =
        typeof window === "undefined"
          ? null
          : window.localStorage.getItem("livecv:last-candidate");
      const preferred = selectId || candidateIdRef.current || stored;
      const nextId = items.some((item) => item.id === preferred)
        ? preferred
        : items[0]?.id || null;
      candidateIdRef.current = nextId;
      setCandidateId(nextId);
      setTab(nextId ? rememberedTab(nextId) || "chat" : "chat");
      setError("");
      return items;
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "后端连接失败");
      return [];
    } finally {
      setLoading(false);
    }
  }, []);

  const refreshModels = useCallback(async () => {
    try {
      setModelSettings(await loadModelSettings());
      setModelError("");
    } catch (requestError) {
      setModelError(
        requestError instanceof Error
          ? requestError.message
          : "模型配置读取失败",
      );
    }
  }, []);

  useEffect(() => {
    void refresh();
    void refreshModels();
  }, [refresh, refreshModels]);

  useEffect(() => {
    const collapsed =
      window.localStorage.getItem("livecv:sidebar-collapsed") === "true";
    setSidebarCollapsed(collapsed);
  }, []);

  useEffect(() => {
    if (!candidateId) return;
    window.localStorage.setItem("livecv:last-candidate", candidateId);
    window.localStorage.setItem(`livecv:tab:${candidateId}`, tab);
  }, [candidateId, tab]);

  useEffect(() => {
    const openSettings = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key === ",") {
        event.preventDefault();
        setModelSettingsOpen(true);
      }
    };
    window.addEventListener("keydown", openSettings);
    return () => window.removeEventListener("keydown", openSettings);
  }, []);

  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(""), 3500);
    return () => window.clearTimeout(timer);
  }, [notice]);

  const candidate = candidates.find((item) => item.id === candidateId) || null;

  function selectCandidate(id: string) {
    candidateIdRef.current = id;
    setCandidateId(id);
    setCreating(null);
    setTab(rememberedTab(id) || tab);
    setSidebarOpen(false);
  }

  function openImport() {
    setCreating("import");
    setSidebarOpen(false);
  }

  function openStudio() {
    setCreating("studio");
    setSidebarOpen(false);
  }

  function toggleSidebar() {
    setSidebarCollapsed((current) => {
      const next = !current;
      window.localStorage.setItem("livecv:sidebar-collapsed", String(next));
      return next;
    });
  }

  async function confirmDelete() {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      await deleteCandidate(deleteTarget.id);
      window.localStorage.removeItem(`livecv:tab:${deleteTarget.id}`);
      const deletedName = deleteTarget.name;
      setDeleteTarget(null);
      const remaining = await refresh();
      if (remaining.length === 0) setCreating("studio");
      setNotice(`已删除候选人「${deletedName}」及其关联数据`);
    } catch (requestError) {
      setError(
        requestError instanceof Error ? requestError.message : "删除候选人失败",
      );
    } finally {
      setDeleting(false);
    }
  }

  if (loading) {
    return (
      <main className="app-loading">
        <div className="loading-brand"><span>LC</span></div>
        <div>
          <strong>LiveCV</strong>
          <span>正在恢复候选人工作台…</span>
        </div>
        <LoaderCircle className="spin" size={20} />
      </main>
    );
  }

  return (
    <main className={`app-shell ${sidebarCollapsed ? "sidebar-is-collapsed" : ""}`}>
      <Sidebar
        candidates={candidates}
        activeId={candidateId}
        open={sidebarOpen}
        collapsed={sidebarCollapsed}
        models={modelSettings}
        onSelect={selectCandidate}
        onCreate={openImport}
        onStudio={openStudio}
        onClose={() => setSidebarOpen(false)}
        onToggleCollapse={toggleSidebar}
        onOpenModels={() => {
          setModelSettingsOpen(true);
          setSidebarOpen(false);
          if (!modelSettings) void refreshModels();
        }}
      />
      <section className="workspace">
        <button className="mobile-menu" onClick={() => setSidebarOpen(true)}>
          <Menu size={20} />
          <span>{candidate?.name || "候选人工作台"}</span>
          <small>{candidate ? "切换候选人" : "打开导航"}</small>
        </button>
        {error && (
          <div className="global-error">
            <AlertCircle size={18} />
            <span>{error}。请确认后端已在 8000 端口启动。</span>
            <button onClick={() => void refresh()}>重试</button>
          </div>
        )}
        {modelError && !error && (
          <div className="global-error">
            <AlertCircle size={18} />
            <span>模型配置读取失败：{modelError}</span>
            <button onClick={() => void refreshModels()}>重试</button>
          </div>
        )}
        {creating || !candidate ? (
          creating === "import" ? (
            <CandidateImport
              onCreated={async (created) => {
                await refresh(created.id);
                setCreating(null);
                setTab("chat");
              }}
              onCancel={candidate ? () => setCreating(null) : openStudio}
              cancelLabel={candidate ? undefined : "改用 AI 对话生成"}
            />
          ) : (
            <ResumeStudio
              onCreated={async (created) => {
                await refresh(created.id);
                setCreating(null);
                setTab("chat");
              }}
              onCancel={candidate ? () => setCreating(null) : undefined}
            />
          )
        ) : (
          <>
            <CandidateHeader
              candidate={candidate}
              tab={tab}
              models={modelSettings}
              onTabChange={setTab}
              onOpenModels={() => setModelSettingsOpen(true)}
              onDelete={() => setDeleteTarget(candidate)}
            />
            <div className="view-container" key={`${candidate.id}-${tab}`}>
              {tab === "chat" && (
                <ChatView
                  candidate={candidate}
                  models={modelSettings?.config}
                  onOpenModels={() => setModelSettingsOpen(true)}
                />
              )}
              {tab === "mock" && (
                <MockInterviewView
                  candidate={candidate}
                  models={modelSettings?.config}
                />
              )}
              {tab === "diagnosis" && (
                <DiagnosisView
                  candidate={candidate}
                  models={modelSettings?.config}
                />
              )}
              {tab === "resume" && <ResumeAnalysisView candidate={candidate} />}
              {tab === "jd" && (
                <JdMatchView
                  candidate={candidate}
                  onCandidateChanged={() => void refresh(candidate.id)}
                />
              )}
              {tab === "radar" && <RadarView candidate={candidate} />}
              {tab === "knowledge" && <KnowledgeView candidate={candidate} />}
              {tab === "responsibility" && (
                <ResponsibilityView candidate={candidate} />
              )}
            </div>
          </>
        )}
      </section>
      <ModelSettingsModal
        open={modelSettingsOpen}
        settings={modelSettings}
        onClose={() => setModelSettingsOpen(false)}
        onSaved={(saved) => {
          setModelSettings(saved);
          setModelError("");
          setNotice("模型路由已更新，后续请求立即生效");
        }}
      />
      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title={`删除候选人「${deleteTarget?.name || ""}」？`}
        description="此操作会删除简历分块、对话、诊断和模拟面试，并撤销关联 Agent 授权；防篡改责任证据会按审计要求保留。操作无法撤销。"
        confirmLabel="确认删除"
        busy={deleting}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => void confirmDelete()}
      />
      {notice && (
        <div className="app-toast" role="status">
          <CheckCircle2 size={18} />
          <span>{notice}</span>
          <button onClick={() => setNotice("")} aria-label="关闭提示">
            <X size={16} />
          </button>
        </div>
      )}
    </main>
  );
}
