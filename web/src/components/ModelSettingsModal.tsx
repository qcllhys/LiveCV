"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  BrainCircuit,
  CheckCircle2,
  Eye,
  EyeOff,
  LoaderCircle,
  Mic,
  PlugZap,
  Save,
  ShieldCheck,
  Volume2,
  X,
} from "lucide-react";
import {
  saveModelSettings,
  testModelService,
  type ModelTestResult,
} from "@/lib/api";
import type {
  ModelKind,
  ModelServiceConfig,
  ModelSettings,
} from "@/types";
import { ConfirmDialog } from "./ConfirmDialog";

type Props = {
  open: boolean;
  settings: ModelSettings | null;
  onClose: () => void;
  onSaved: (settings: ModelSettings) => void;
};

const kinds: Array<{
  id: ModelKind;
  label: string;
  subtitle: string;
  icon: typeof BrainCircuit;
}> = [
  { id: "llm", label: "LLM", subtitle: "回答与分析", icon: BrainCircuit },
  { id: "asr", label: "ASR", subtitle: "语音转文字", icon: Mic },
  { id: "tts", label: "TTS", subtitle: "文字转语音", icon: Volume2 },
];

function cloneConfig(
  settings: ModelSettings,
): Record<ModelKind, ModelServiceConfig> {
  return {
    llm: { ...settings.config.llm, api_key: "", clear_api_key: false },
    asr: { ...settings.config.asr, api_key: "", clear_api_key: false },
    tts: { ...settings.config.tts, api_key: "", clear_api_key: false },
  };
}

export function ModelSettingsModal({
  open,
  settings,
  onClose,
  onSaved,
}: Props) {
  const [active, setActive] = useState<ModelKind>("llm");
  const [draft, setDraft] = useState<Record<
    ModelKind,
    ModelServiceConfig
  > | null>(null);
  const [showKey, setShowKey] = useState(false);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [message, setMessage] = useState("");
  const [messageTone, setMessageTone] = useState<
    "neutral" | "success" | "warning" | "error"
  >("neutral");
  const [testResult, setTestResult] = useState<ModelTestResult | null>(null);
  const [dirty, setDirty] = useState(false);
  const [confirmClose, setConfirmClose] = useState(false);
  const initializedRef = useRef(false);

  useEffect(() => {
    if (open && settings && !initializedRef.current) {
      initializedRef.current = true;
      setDraft(cloneConfig(settings));
      setMessage("");
      setMessageTone("neutral");
      setTestResult(null);
      setDirty(false);
    }
    if (!open) initializedRef.current = false;
  }, [open, settings]);

  useEffect(() => {
    if (!open) return;
    const previousOverflow = document.body.style.overflow;
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !confirmClose) requestClose();
    };
    document.body.style.overflow = "hidden";
    window.addEventListener("keydown", closeOnEscape);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener("keydown", closeOnEscape);
    };
  }, [confirmClose, dirty, onClose, open]);

  const provider = useMemo(
    () =>
      settings?.options[active].providers.find(
        (item) => item.id === draft?.[active].provider,
      ),
    [active, draft, settings],
  );

  if (!open) return null;

  function update<K extends keyof ModelServiceConfig>(
    field: K,
    value: ModelServiceConfig[K],
  ) {
    setDraft((current) =>
      current
        ? {
            ...current,
            [active]: { ...current[active], [field]: value },
          }
        : current,
    );
    setMessage("");
    setMessageTone("neutral");
    setTestResult(null);
    setDirty(true);
  }

  function updateApiKey(value: string) {
    setDraft((currentDraft) =>
      currentDraft
        ? {
            ...currentDraft,
            [active]: {
              ...currentDraft[active],
              api_key: value,
              clear_api_key: false,
            },
          }
        : currentDraft,
    );
    setMessage("");
    setMessageTone("neutral");
    setTestResult(null);
    setDirty(true);
  }

  function clearApiKey() {
    setDraft((currentDraft) =>
      currentDraft
        ? {
            ...currentDraft,
            [active]: {
              ...currentDraft[active],
              api_key: "",
              api_key_set: false,
              api_key_masked: "",
              clear_api_key: true,
            },
          }
        : currentDraft,
    );
    setMessage("保存后将清除该服务已经存储的 API Key。");
    setMessageTone("warning");
    setTestResult(null);
    setDirty(true);
  }

  function requestClose() {
    if (dirty) {
      setConfirmClose(true);
      return;
    }
    onClose();
  }

  async function save(testAfterSave = false) {
    if (!draft) return;
    setSaving(true);
    setMessage("");
    setMessageTone("neutral");
    setTestResult(null);
    try {
      const saved = await saveModelSettings(draft);
      onSaved(saved);
      setDraft(cloneConfig(saved));
      setMessage("配置已保存到本地数据库，立即生效，无需重启服务。");
      setMessageTone("success");
      setDirty(false);
      if (testAfterSave) {
        setTesting(true);
        try {
          setTestResult(await testModelService(active));
          setMessageTone("success");
        } catch (testError) {
          setMessage(
            `配置已保存，但连通测试失败：${
              testError instanceof Error ? testError.message : "未知错误"
            }`,
          );
          setMessageTone("warning");
        } finally {
          setTesting(false);
        }
      }
    } catch (requestError) {
      setMessage(
        requestError instanceof Error ? requestError.message : "保存失败",
      );
      setMessageTone("error");
    } finally {
      setSaving(false);
    }
  }

  const current = draft?.[active];
  const localMode =
    current?.provider === "browser" || current?.provider === "local_rules";

  return (
    <>
      <div
        className="model-modal-backdrop"
        role="presentation"
        onMouseDown={(event) => {
          if (event.target === event.currentTarget) requestClose();
        }}
      >
        <section
          className="model-modal"
          role="dialog"
          aria-modal="true"
          aria-labelledby="model-settings-title"
        >
          <header className="model-modal-header">
            <div>
              <span className="model-modal-kicker">
                <PlugZap size={14} />
                RUNTIME MODEL ROUTER
              </span>
              <h2 id="model-settings-title">模型控制台</h2>
              <p>分别选择 LLM、ASR 和 TTS，保存后当前会话立即使用新配置。</p>
            </div>
            <button onClick={requestClose} aria-label="关闭模型控制台">
              <X size={20} />
            </button>
          </header>

          {!settings || !current ? (
            <div className="model-modal-loading">
              <LoaderCircle className="spin" size={24} />
              正在读取模型配置…
            </div>
          ) : (
            <>
            <div className="model-tabs">
              {kinds.map((kind) => {
                const Icon = kind.icon;
                const status = settings.status[kind.id];
                return (
                  <button
                    key={kind.id}
                    className={active === kind.id ? "active" : ""}
                    onClick={() => {
                      setActive(kind.id);
                      setMessage("");
                      setTestResult(null);
                    }}
                  >
                    <span><Icon size={18} /></span>
                    <div>
                      <strong>{kind.label}</strong>
                      <small>{kind.subtitle}</small>
                    </div>
                    <i className={status.configured ? "ready" : ""} />
                  </button>
                );
              })}
            </div>

            <div className="model-form">
              <div className="model-form-intro">
                <div>
                  <strong>{kinds.find((kind) => kind.id === active)?.label} 服务</strong>
                  <span>{provider?.description}</span>
                </div>
                <span className={localMode ? "local" : "remote"}>
                  {localMode ? "本地 / 浏览器" : "远程 API"}
                </span>
              </div>

              <label>
                接入方式
                <select
                  value={current.provider}
                  onChange={(event) => update("provider", event.target.value)}
                >
                  {settings.options[active].providers.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.label}
                    </option>
                  ))}
                </select>
              </label>

              {!localMode && (
                <>
                  <label>
                    Base URL
                    <input
                      type="url"
                      value={current.base_url}
                      onChange={(event) => update("base_url", event.target.value)}
                      placeholder="例如 https://api.example.com/v1"
                      spellCheck={false}
                    />
                    <small>可填写 API 根地址，也可直接填写对应的完整接口地址。</small>
                  </label>

                  <div className="model-form-row">
                    <label>
                      模型名称
                      <input
                        value={current.model}
                        onChange={(event) => update("model", event.target.value)}
                        placeholder="输入服务端实际模型名称"
                        list={`model-options-${active}`}
                        spellCheck={false}
                      />
                      <datalist id={`model-options-${active}`}>
                        {settings.options[active].models.map((model) => (
                          <option key={model} value={model} />
                        ))}
                      </datalist>
                    </label>
                    {active === "tts" && (
                      <label>
                        音色
                        <input
                          value={current.voice}
                          onChange={(event) => update("voice", event.target.value)}
                          placeholder="alloy"
                          list="voice-options"
                        />
                        <datalist id="voice-options">
                          {settings.options.voices.map((voice) => (
                            <option key={voice} value={voice} />
                          ))}
                        </datalist>
                      </label>
                    )}
                  </div>

                  <label>
                    API Key
                    <div className="secret-input">
                      <input
                        type={showKey ? "text" : "password"}
                        value={current.api_key}
                        onChange={(event) => updateApiKey(event.target.value)}
                        placeholder={
                          current.api_key_set
                            ? `已设置 ${current.api_key_masked}；留空不修改`
                            : "输入 API Key（若服务无需密钥可留空）"
                        }
                        autoComplete="new-password"
                        spellCheck={false}
                      />
                      <button
                        type="button"
                        onClick={() => setShowKey((value) => !value)}
                        aria-label={showKey ? "隐藏 API Key" : "显示 API Key"}
                      >
                        {showKey ? <EyeOff size={17} /> : <Eye size={17} />}
                      </button>
                    </div>
                    <div className="secret-help">
                      <small>密钥不会返回浏览器；再次打开时只能看到脱敏状态。</small>
                      {current.api_key_set && (
                        <button type="button" onClick={clearApiKey}>
                          清除已保存密钥
                        </button>
                      )}
                    </div>
                  </label>
                </>
              )}

              <div className="privacy-route">
                <ShieldCheck size={18} />
                <div>
                  <strong>隐私路由</strong>
                  <span>
                    三类服务相互独立。ASR / TTS 选择浏览器模式时，语音不经过 LiveCV 后端。
                  </span>
                </div>
              </div>

              {(message || testResult) && (
                <div className={`model-message ${messageTone}`}>
                  {testResult?.ok && <CheckCircle2 size={17} />}
                  <span>
                    {testResult
                      ? `${testResult.detail} · ${testResult.latency_ms} ms`
                      : message}
                  </span>
                </div>
              )}
            </div>

            <footer className="model-modal-footer">
              <span>
                {dirty ? "有未保存的修改" : settings.storage}
              </span>
              <div>
                <button className="secondary-button" onClick={requestClose}>
                  取消
                </button>
                <button
                  className="secondary-button"
                  onClick={() => void save(true)}
                  disabled={saving || testing}
                >
                  {testing ? (
                    <LoaderCircle className="spin" size={16} />
                  ) : (
                    <PlugZap size={16} />
                  )}
                  保存并测试当前服务
                </button>
                <button
                  className="primary-button"
                  onClick={() => void save()}
                  disabled={saving}
                >
                  {saving ? (
                    <LoaderCircle className="spin" size={16} />
                  ) : (
                    <Save size={16} />
                  )}
                  保存配置
                </button>
              </div>
            </footer>
            </>
          )}
        </section>
      </div>
      <ConfirmDialog
        open={confirmClose}
        title="放弃未保存的模型配置？"
        description="当前对 LLM、ASR 或 TTS 的修改尚未保存。离开后，这些草稿将不会生效。"
        confirmLabel="放弃修改"
        onCancel={() => setConfirmClose(false)}
        onConfirm={() => {
          setConfirmClose(false);
          onClose();
        }}
      />
    </>
  );
}
