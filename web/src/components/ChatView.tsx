"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import {
  ArrowDown,
  Bot,
  Check,
  ChevronDown,
  CircleStop,
  Copy,
  CornerDownLeft,
  SearchCheck,
  Settings2,
  Sparkles,
  Volume2,
} from "lucide-react";
import { streamCandidateChat } from "@/lib/api";
import { speak } from "@/lib/speech";
import type {
  Candidate,
  Evidence,
  ModelKind,
  ModelServiceConfig,
} from "@/types";
import { AudioInput } from "./AudioInput";

type ChatMessage = {
  role: "user" | "assistant";
  content: string;
  evidence?: Evidence[];
  trace?: string[];
};

const pressureQuestions = [
  "这个项目里你本人到底做了什么？",
  "为什么选这个方案，替代方案有什么问题？",
  "简历中的结果数据是怎么测出来的？",
  "如果流量扩大 10 倍，你的方案哪里会先出问题？",
];

export function ChatView({
  candidate,
  models,
  onOpenModels,
}: {
  candidate: Candidate;
  models?: Record<ModelKind, ModelServiceConfig>;
  onOpenModels: () => void;
}) {
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      role: "assistant",
      content: `面试官您好，我是${candidate.name}。我的回答会严格基于已导入简历和补充材料；没有记录的事实我会明确说明。您可以从项目经历、技术取舍或个人贡献开始追问。`,
    },
  ]);
  const [input, setInput] = useState("");
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [autoSpeak, setAutoSpeak] = useState(false);
  const [error, setError] = useState("");
  const [copiedIndex, setCopiedIndex] = useState<number | null>(null);
  const [followOutput, setFollowOutput] = useState(true);
  const [showJump, setShowJump] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);
  const messageListRef = useRef<HTMLDivElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    setAutoSpeak(window.localStorage.getItem("livecv:auto-speak") === "true");
    return () => abortRef.current?.abort();
  }, []);

  useEffect(() => {
    if (followOutput) {
      bottomRef.current?.scrollIntoView({
        behavior: loading ? "auto" : "smooth",
      });
    }
  }, [followOutput, loading, messages]);

  function handleMessageScroll() {
    const element = messageListRef.current;
    if (!element) return;
    const distance =
      element.scrollHeight - element.scrollTop - element.clientHeight;
    const atBottom = distance < 96;
    setFollowOutput(atBottom);
    setShowJump(!atBottom);
  }

  async function copyMessage(content: string, index: number) {
    try {
      await navigator.clipboard.writeText(content);
      setCopiedIndex(index);
      window.setTimeout(() => {
        setCopiedIndex((current) => (current === index ? null : current));
      }, 1600);
    } catch {
      setError("浏览器拒绝访问剪贴板，请手动选择文字复制。");
    }
  }

  function stopGeneration() {
    abortRef.current?.abort();
  }

  async function submit(event?: FormEvent) {
    event?.preventDefault();
    const question = input.trim();
    if (!question || loading) return;
    setInput("");
    setError("");
    setLoading(true);
    setFollowOutput(true);
    setShowJump(false);
    setMessages((current) => [
      ...current,
      { role: "user", content: question },
      { role: "assistant", content: "" },
    ]);

    let completedAnswer = "";
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      await streamCandidateChat(
        candidate.id,
        question,
        conversationId,
        (eventData) => {
          const type = String(eventData.type || "");
          if (type === "session") {
            setConversationId(String(eventData.conversation_id));
          }
          if (type === "delta") {
            const delta = String(eventData.text || "");
            completedAnswer += delta;
            setMessages((current) => {
              const copy = [...current];
              const last = copy[copy.length - 1];
              copy[copy.length - 1] = { ...last, content: last.content + delta };
              return copy;
            });
          }
          if (type === "evidence") {
            const evidence = eventData.items as Evidence[];
            setMessages((current) => {
              const copy = [...current];
              copy[copy.length - 1] = { ...copy[copy.length - 1], evidence };
              return copy;
            });
          }
          if (type === "trace") {
            const trace = eventData.steps as string[];
            setMessages((current) => {
              const copy = [...current];
              copy[copy.length - 1] = { ...copy[copy.length - 1], trace };
              return copy;
            });
          }
          if (type === "warning") setError(String(eventData.message || ""));
          if (type === "error") {
            throw new Error(String(eventData.message || "回答失败"));
          }
        },
        controller.signal,
      );
      if (autoSpeak && completedAnswer) {
        void speak(completedAnswer, models?.tts);
      }
    } catch (requestError) {
      const aborted =
        requestError instanceof Error && requestError.name === "AbortError";
      setError(
        aborted
          ? "已停止本次生成，已收到的内容会保留。"
          : requestError instanceof Error
            ? requestError.message
            : "对话失败",
      );
      setMessages((current) => {
        const copy = [...current];
        const last = copy[copy.length - 1];
        if (!last.content) {
          last.content = aborted
            ? "本次回答已停止。"
            : "抱歉，本次回答生成失败，请重试。";
        }
        return copy;
      });
    } finally {
      if (abortRef.current === controller) abortRef.current = null;
      setLoading(false);
    }
  }

  return (
    <div className="chat-layout">
      <section className="chat-main">
        <div className="chat-toolbar">
          <div>
            <span className="live-indicator" />
            <strong>你是面试官</strong>
            <small>候选人回答受简历证据约束</small>
          </div>
          <label className="toggle">
            <input
              type="checkbox"
              checked={autoSpeak}
              onChange={(event) => {
                setAutoSpeak(event.target.checked);
                window.localStorage.setItem(
                  "livecv:auto-speak",
                  String(event.target.checked),
                );
              }}
            />
            <span />
            <Volume2 size={15} />
            自动朗读回答
          </label>
          <button className="model-route" onClick={onOpenModels}>
            <span>LLM</span>
            <strong>{models?.llm.model || "本地规则"}</strong>
            <i />
            <span>TTS</span>
            <strong>
              {models?.tts.provider === "browser"
                ? "浏览器"
                : models?.tts.model || "浏览器"}
            </strong>
            <Settings2 size={13} />
          </button>
        </div>

        <div
          className="message-list"
          ref={messageListRef}
          onScroll={handleMessageScroll}
          aria-live="polite"
        >
          {messages.map((message, index) => (
            <article key={index} className={`message ${message.role}`}>
              <div className="message-avatar">
                {message.role === "assistant" ? <Bot size={19} /> : "你"}
              </div>
              <div className="message-content">
                <div className="message-meta">
                  <strong>{message.role === "assistant" ? candidate.name : "面试官"}</strong>
                  {message.role === "assistant" && <span>候选人 Agent</span>}
                </div>
                <div className="message-text">
                  {message.content ||
                    (loading && index === messages.length - 1 ? (
                      <span className="typing"><i /><i /><i /></span>
                    ) : null)}
                </div>
                {message.trace && (
                  <details className="message-trace">
                    <summary><Sparkles size={15} />回答过程<ChevronDown size={14} /></summary>
                    {message.trace.map((step, stepIndex) => (
                      <p key={step}><span>{stepIndex + 1}</span>{step}</p>
                    ))}
                  </details>
                )}
                {message.evidence && message.evidence.length > 0 && (
                  <details className="evidence-panel">
                    <summary><SearchCheck size={15} />引用 {message.evidence.length} 个简历证据<ChevronDown size={14} /></summary>
                    <div>
                      {message.evidence.map((item) => (
                        <blockquote key={item.id}>
                          <strong>{item.title}</strong>
                          <p>{item.content}</p>
                          <span>{item.source === "resume" ? "原始简历" : "补充材料"} · 相关度 {Math.round(item.score * 100)}%</span>
                        </blockquote>
                      ))}
                    </div>
                  </details>
                )}
                {message.content && (
                  <div className="message-actions">
                    <button
                      onClick={() => void copyMessage(message.content, index)}
                      title="复制这条消息"
                    >
                      {copiedIndex === index ? <Check size={14} /> : <Copy size={14} />}
                      {copiedIndex === index ? "已复制" : "复制"}
                    </button>
                    {message.role === "assistant" && (
                      <button
                        onClick={() => void speak(message.content, models?.tts)}
                        title="朗读这条回答"
                      >
                        <Volume2 size={14} />朗读
                      </button>
                    )}
                  </div>
                )}
              </div>
            </article>
          ))}
          <div ref={bottomRef} />
        </div>
        {showJump && (
          <button
            className="jump-to-latest"
            onClick={() => {
              setFollowOutput(true);
              setShowJump(false);
              bottomRef.current?.scrollIntoView({ behavior: "smooth" });
            }}
          >
            <ArrowDown size={15} />回到最新回答
          </button>
        )}

        <div className="chat-composer">
          <div className="question-chips">
            {pressureQuestions.map((question) => (
              <button key={question} onClick={() => setInput(question)} disabled={loading}>
                {question}
              </button>
            ))}
          </div>
          <form onSubmit={(event) => void submit(event)}>
            <textarea
              value={input}
              onChange={(event) => setInput(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey) {
                  event.preventDefault();
                  void submit();
                }
              }}
              placeholder={`继续拷问 ${candidate.name}，例如：这个指标是如何验证的？`}
              rows={3}
              disabled={loading}
            />
            <div className="composer-footer">
              <AudioInput
                asr={models?.asr}
                disabled={loading}
                onText={(text) => setInput((current) => `${current}${current ? " " : ""}${text}`)}
              />
              <button
                className={`send-button ${loading ? "stop" : ""}`}
                type={loading ? "button" : "submit"}
                onClick={loading ? stopGeneration : undefined}
                disabled={!loading && !input.trim()}
              >
                {loading ? <CircleStop size={18} /> : <CornerDownLeft size={18} />}
                {loading ? "停止生成" : "发送追问"}
              </button>
            </div>
            <div className="composer-hint">
              <span>Enter 发送 · Shift + Enter 换行</span>
              <span>回答严格受当前候选人证据约束</span>
            </div>
          </form>
          {error && <p className="inline-error">{error}</p>}
        </div>
      </section>

      <aside className="interviewer-guide">
        <span className="eyebrow">INTERVIEWER PLAYBOOK</span>
        <h3>如何把简历问穿</h3>
        <div><span>01</span><p><strong>先问边界</strong>区分团队成果和个人贡献</p></div>
        <div><span>02</span><p><strong>再问取舍</strong>为什么选它，代价是什么</p></div>
        <div><span>03</span><p><strong>追问证据</strong>数字来源、测量口径和基线</p></div>
        <div><span>04</span><p><strong>压力测试</strong>失败场景、容量上限和复盘</p></div>
        <div className="truth-note">
          <SearchCheck size={18} />
          <p>每次回答都会展示命中的简历片段，方便检查候选人有没有“编故事”。</p>
        </div>
      </aside>
    </div>
  );
}
