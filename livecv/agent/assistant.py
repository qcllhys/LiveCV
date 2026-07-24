"""LiveKit Agent 适配层。"""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterable
from dataclasses import dataclass
from typing import Any

from livekit.agents import Agent, llm
from livekit.agents.llm import ToolError

from livecv.config.settings import RagToolMode
from livecv.context.manager import ContextManager
from livecv.interview.client import InterviewClient, InterviewClientError
from livecv.logging.events import EventLogger

logger = logging.getLogger("agent.voice")


@dataclass
class _TurnLatencyTrace:
    """保存单轮对话里模型与工具链路的关键时间点。"""

    turn_index: int
    inference_started_at: float
    llm_cycle_index: int = 0
    llm_cycle_started_at: float | None = None
    tool_decision_at: float | None = None
    rag_completed_at: float | None = None
    tool_returned_at: float | None = None
    output_started_at: float | None = None
    used_tool: bool = False


class VoiceAssistant(Agent):
    """只负责连接 LiveKit hooks、工具调用和 ContextManager。"""

    def __init__(
        self,
        *,
        context_manager: ContextManager,
        session_system_prompt: str,
        rag_tool_mode: RagToolMode,
        event_logger: EventLogger | None = None,
        interview_client: InterviewClient | None = None,
        candidate_session_id: str = "",
        candidate_model: str = "",
        candidate_rag_grounding: bool = True,
    ) -> None:
        """初始化语音助手。"""

        self.context_manager = context_manager
        self.event_logger = event_logger
        self.rag_tool_mode = rag_tool_mode
        self.interview_client = interview_client
        self.candidate_session_id = candidate_session_id.strip()
        self.candidate_model = candidate_model.strip()
        self.candidate_rag_grounding = candidate_rag_grounding
        self._turn_index = 0
        self._turn_traces: dict[int, _TurnLatencyTrace] = {}
        self._last_recorded_user_count = 0
        super().__init__(instructions=session_system_prompt)

    async def on_user_turn_completed(self, turn_ctx: llm.ChatContext, new_message: llm.ChatMessage) -> None:
        """用户说完后的轻量事件记录，实际上下文在 llm_node 中准备。"""

        del turn_ctx
        user_text = (new_message.text_content or "").strip()
        self._log(
            "user_turn.completed",
            {"turn_index": self._turn_index, "text_len": len(user_text), "text_preview": user_text[:80]},
        )

    def llm_node(
        self,
        chat_ctx: llm.ChatContext,
        tools: list[llm.Tool],
        model_settings: Any,
    ) -> AsyncIterable[llm.ChatChunk | str]:
        """调用底层 LLM；通话中不再动态拼接系统上下文。"""

        user_messages = self._user_texts(chat_ctx)
        latest_user_text = user_messages[-1] if user_messages else ""
        turn_index = self._ensure_user_turns_recorded(user_messages)
        if self.interview_client is not None and self.candidate_session_id:
            return self._candidate_llm_node(
                question=latest_user_text,
                turn_index=turn_index,
            )
        trace = self._begin_llm_trace(turn_index)
        rag_mode = self.rag_tool_mode
        active_tools = tools if rag_mode == "auto" else self._without_knowledge_tool(tools)

        async def _stream() -> AsyncIterable[llm.ChatChunk | str]:
            self._log(
                "context.fixed_prompt_used",
                {
                    "turn_index": turn_index,
                    "user_text": latest_user_text[:80],
                    "rag_tool_mode": rag_mode,
                    "tools_enabled": rag_mode == "auto",
                    "tool_count": len(active_tools),
                },
            )
            assistant_parts: list[str] = []
            async for chunk in Agent.default.llm_node(self, chat_ctx, active_tools, model_settings):
                self._observe_llm_chunk(trace, chunk)
                text = self._chunk_text(chunk)
                if text:
                    assistant_parts.append(text)
                yield chunk
            assistant_text = "".join(assistant_parts).strip()
            if assistant_text:
                self.context_manager.record_assistant_message(
                    content=assistant_text,
                    turn_index=self._turn_index,
                )
                used_rag = bool(
                    [
                        item
                        for item in self.context_manager.store.read_rag_context()
                        if item.get("turn_index") == self._turn_index
                    ]
                )
                length_payload = {
                    "turn_index": self._turn_index,
                    "char_count": len(assistant_text),
                    "tts_text_chars": len(assistant_text),
                    "tts_text_chars_source": "assistant_text",
                    "too_long": len(assistant_text) > 180,
                    "used_rag": used_rag,
                    "rag_tool_mode": rag_mode,
                }
                self._log("assistant.answer_length", length_payload)
                self._log(
                    "assistant.message.recorded",
                    {
                        "turn_index": self._turn_index,
                        "text_len": len(assistant_text),
                        "used_rag": used_rag,
                        "rag_tool_mode": rag_mode,
                    },
                )
            if assistant_text or trace.output_started_at is not None:
                self._finish_turn_trace(turn_index)

        return _stream()

    def _candidate_llm_node(
        self,
        *,
        question: str,
        turn_index: int,
    ) -> AsyncIterable[llm.ChatChunk | str]:
        """在用户担任面试官时，流式输出简历候选人的回答。"""

        async def _stream() -> AsyncIterable[llm.ChatChunk | str]:
            if not question.strip():
                return
            evidence = ""
            if self.candidate_rag_grounding and self.rag_tool_mode == "auto":
                try:
                    rag_result = await self.context_manager.query_knowledge_base(
                        query=question,
                        original_query=question,
                        turn_index=turn_index,
                        source="candidate_grounding",
                        tool_name="candidate_resume_grounding",
                    )
                    evidence = rag_result.context_block or ""
                    self._log(
                        "candidate.rag.completed",
                        {
                            "turn_index": turn_index,
                            "hit": rag_result.hit,
                            "context_len": len(evidence),
                            "request_id": rag_result.request_id,
                        },
                    )
                except Exception as exc:
                    self._log(
                        "candidate.rag.failed",
                        {"turn_index": turn_index, "error": str(exc)},
                    )

            answer_parts: list[str] = []
            self._log(
                "candidate.answer.started",
                {
                    "turn_index": turn_index,
                    "question_len": len(question),
                    "evidence_len": len(evidence),
                },
            )
            try:
                assert self.interview_client is not None
                async for text in self.interview_client.stream_candidate_answer(
                    session_id=self.candidate_session_id,
                    question=question,
                    evidence=evidence,
                    model=self.candidate_model,
                ):
                    answer_parts.append(text)
                    yield text
            except InterviewClientError as exc:
                fallback = "抱歉，候选人模拟服务暂时不可用，请稍后重新提问。"
                answer_parts.append(fallback)
                self._log(
                    "candidate.answer.failed",
                    {"turn_index": turn_index, "error": str(exc)},
                )
                yield fallback

            answer = "".join(answer_parts).strip()
            if answer:
                self.context_manager.record_assistant_message(
                    content=answer,
                    turn_index=turn_index,
                )
            self._log(
                "candidate.answer.completed",
                {
                    "turn_index": turn_index,
                    "answer_len": len(answer),
                    "evidence_len": len(evidence),
                },
            )

        return _stream()

    @llm.function_tool(
        name="search_knowledge_base",
        description=(
            "查询用户的个人知识库。"
            "当问题需要依据知识库、文档、资料、项目内容或长期记忆回答时调用。"
            "工具返回结果会直接作为回答用户问题的依据，调用后应优先依据返回结果作答。"
            "如果返回结果依据不足，只能如实说明知识库依据不足，不要编造。"
            "闲聊、问候、简单确认、普通解释不要调用。"
        ),
    )
    async def search_knowledge_base(self, query: str) -> str:
        """查询个人知识库并返回可用于回答的精简上下文。"""

        return await self._query_knowledge_base_tool_text(query=query, source="tool")

    async def _query_knowledge_base_tool_text(self, *, query: str, source: str) -> str:
        """查询知识库并返回工具或强制模式可用文本。"""

        clean_query = query.strip()
        turn_index = self._turn_index
        trace = self._get_turn_trace(turn_index)
        start = time.perf_counter()
        self._log(
            "rag.tool.started",
            {
                "turn_index": turn_index,
                "tool_name": "search_knowledge_base",
                "query": clean_query[:120],
                "elapsed_ms_from_inference_start": self._elapsed_ms_between(trace.inference_started_at, start),
            },
        )
        try:
            result = await self.context_manager.query_knowledge_base(
                query=clean_query,
                original_query=clean_query,
                turn_index=turn_index,
                source=source,
                tool_name="search_knowledge_base",
            )
        except Exception as exc:
            finished_at = time.perf_counter()
            latency_ms = self._elapsed_ms_between(start, finished_at)
            self._log(
                "rag.tool.failed",
                {
                    "turn_index": turn_index,
                    "tool_name": "search_knowledge_base",
                    "latency_ms": latency_ms,
                    "elapsed_ms_from_inference_start": self._elapsed_ms_between(trace.inference_started_at, finished_at),
                    "error": str(exc),
                    "error_type": type(exc).__name__,
                },
            )
            raise ToolError("知识库查询失败，请说明暂时无法查询知识库。") from exc

        finished_at = time.perf_counter()
        latency_ms = self._elapsed_ms_between(start, finished_at)
        trace.rag_completed_at = finished_at
        context_len = len(result.context_block or "")
        self._log(
            "latency.rag_retrieval_completed",
            {
                "turn_index": turn_index,
                "tool_name": "search_knowledge_base",
                "used_tool": True,
                "request_id": result.request_id,
                "hit": result.hit,
                "has_context": bool(result.context_block),
                "context_len": context_len,
                "rag_latency_ms": latency_ms,
                "elapsed_ms_from_inference_start": self._elapsed_ms_between(trace.inference_started_at, finished_at),
                "elapsed_ms_from_tool_decision": self._elapsed_ms_since(trace.tool_decision_at, finished_at),
            },
        )
        payload = {
            "turn_index": turn_index,
            "tool_name": "search_knowledge_base",
            "latency_ms": latency_ms,
            "hit": result.hit,
            "has_context": bool(result.context_block),
            "context_len": context_len,
            "request_id": result.request_id,
            "metrics": result.metrics,
            "error": result.error,
        }
        event_name = "rag.tool.completed" if result.error is None else "rag.tool.failed"
        self._log(event_name, payload)
        if result.error:
            raise ToolError("知识库查询失败，请说明暂时无法查询知识库。")
        if not result.context_block:
            returned_text = "知识库检索结果：未找到足够依据。"
        else:
            returned_text = result.context_block
        returned_at = time.perf_counter()
        trace.tool_returned_at = returned_at
        self._log(
            "latency.tool_returned",
            {
                "turn_index": turn_index,
                "tool_name": "search_knowledge_base",
                "used_tool": True,
                "request_id": result.request_id,
                "returned_text_len": len(returned_text),
                "elapsed_ms_from_inference_start": self._elapsed_ms_between(trace.inference_started_at, returned_at),
                "elapsed_ms_from_rag_completed": self._elapsed_ms_since(trace.rag_completed_at, returned_at),
                "elapsed_ms_from_tool_decision": self._elapsed_ms_since(trace.tool_decision_at, returned_at),
            },
        )
        return returned_text

    def _ensure_user_turns_recorded(self, user_texts: list[str]) -> int:
        """确保 ChatContext 中新增的用户输入都被记录。"""

        if len(user_texts) <= self._last_recorded_user_count:
            return self._turn_index
        for text in user_texts[self._last_recorded_user_count :]:
            clean_text = text.strip()
            if not clean_text:
                continue
            self._turn_index += 1
            self.context_manager.record_user_message(content=clean_text, turn_index=self._turn_index)
            self._log(
                "user.message.recorded",
                {"turn_index": self._turn_index, "text_len": len(clean_text), "text_preview": clean_text[:80]},
            )
        self._last_recorded_user_count = len(user_texts)
        return self._turn_index

    def _log(self, event_name: str, payload: dict[str, Any]) -> None:
        """记录运行事件。"""

        logger.info(event_name, extra=payload)
        if self.event_logger is not None:
            self.event_logger.append(event_name, payload)

    @staticmethod
    def _without_knowledge_tool(tools: list[llm.Tool]) -> list[llm.Tool]:
        """从工具列表中移除知识库工具。"""

        return [tool for tool in tools if not VoiceAssistant._is_knowledge_tool(tool)]

    @staticmethod
    def _is_knowledge_tool(tool: llm.Tool) -> bool:
        """判断 LiveKit 工具对象是否是知识库工具。"""

        candidates = {
            str(getattr(tool, "id", "") or ""),
            str(getattr(tool, "name", "") or ""),
        }
        function_info = getattr(tool, "function_info", None)
        if function_info is not None:
            candidates.add(str(getattr(function_info, "name", "") or ""))
        return "search_knowledge_base" in candidates

    @staticmethod
    def _latest_user_text(chat_ctx: llm.ChatContext) -> str:
        """从 ChatContext 里取最近用户文本。"""

        texts = VoiceAssistant._user_texts(chat_ctx)
        return texts[-1] if texts else ""

    @staticmethod
    def _user_texts(chat_ctx: llm.ChatContext) -> list[str]:
        """从 ChatContext 里提取所有用户文本。"""

        msgs = getattr(chat_ctx, "messages", [])
        if callable(msgs):
            msgs = msgs()
        texts: list[str] = []
        for msg in reversed(list(msgs or [])):
            if getattr(msg, "role", None) == "user":
                text = (msg.text_content or "").strip()
                if text:
                    texts.append(text)
        return list(reversed(texts))

    def _begin_llm_trace(self, turn_index: int) -> _TurnLatencyTrace:
        """为当前轮次创建或续用延迟追踪状态。"""

        trace = self._turn_traces.get(turn_index)
        if trace is None:
            started_at = time.perf_counter()
            trace = _TurnLatencyTrace(
                turn_index=turn_index,
                inference_started_at=started_at,
                llm_cycle_index=1,
                llm_cycle_started_at=started_at,
            )
            self._turn_traces[turn_index] = trace
            self._log(
                "latency.inference_started",
                {
                    "turn_index": turn_index,
                    "llm_cycle_index": trace.llm_cycle_index,
                    "elapsed_ms_from_inference_start": 0.0,
                },
            )
            return trace

        trace.llm_cycle_index += 1
        trace.llm_cycle_started_at = time.perf_counter()
        return trace

    def _observe_llm_chunk(self, trace: _TurnLatencyTrace, chunk: llm.ChatChunk | str) -> None:
        """在流式输出过程中识别工具决策点和首个模型输出。"""

        if isinstance(chunk, str):
            tool_calls: list[Any] = []
        else:
            delta = getattr(chunk, "delta", None)
            tool_calls = list(getattr(delta, "tool_calls", None) or [])

        if tool_calls and trace.tool_decision_at is None:
            decided_at = time.perf_counter()
            trace.tool_decision_at = decided_at
            trace.used_tool = True
            self._log(
                "latency.tool_decision",
                {
                    "turn_index": trace.turn_index,
                    "llm_cycle_index": trace.llm_cycle_index,
                    "used_tool": True,
                    "tool_names": [call.name for call in tool_calls],
                    "tool_call_ids": [call.call_id for call in tool_calls if getattr(call, "call_id", None)],
                    "tool_call_count": len(tool_calls),
                    "elapsed_ms_from_inference_start": self._elapsed_ms_between(trace.inference_started_at, decided_at),
                    "elapsed_ms_from_llm_cycle_start": self._elapsed_ms_since(trace.llm_cycle_started_at, decided_at),
                },
            )

        text = self._chunk_text(chunk)
        if text and trace.tool_decision_at is None:
            decided_at = time.perf_counter()
            trace.tool_decision_at = decided_at
            trace.used_tool = False
            self._log(
                "latency.tool_decision",
                {
                    "turn_index": trace.turn_index,
                    "llm_cycle_index": trace.llm_cycle_index,
                    "used_tool": False,
                    "decision_basis": "first_text_chunk",
                    "elapsed_ms_from_inference_start": self._elapsed_ms_between(trace.inference_started_at, decided_at),
                    "elapsed_ms_from_llm_cycle_start": self._elapsed_ms_since(trace.llm_cycle_started_at, decided_at),
                },
            )

        if not text or trace.output_started_at is not None:
            return
        if trace.used_tool and trace.tool_returned_at is None:
            return

        started_at = time.perf_counter()
        trace.output_started_at = started_at
        payload = {
            "turn_index": trace.turn_index,
            "llm_cycle_index": trace.llm_cycle_index,
            "used_tool": trace.used_tool,
            "text_preview": text[:80],
            "elapsed_ms_from_inference_start": self._elapsed_ms_between(trace.inference_started_at, started_at),
            "elapsed_ms_from_llm_cycle_start": self._elapsed_ms_since(trace.llm_cycle_started_at, started_at),
        }
        if trace.tool_returned_at is not None:
            payload["elapsed_ms_from_tool_return"] = self._elapsed_ms_since(trace.tool_returned_at, started_at)
        elif trace.tool_decision_at is not None:
            payload["elapsed_ms_from_tool_decision"] = self._elapsed_ms_since(trace.tool_decision_at, started_at)
        self._log("latency.model_output_started", payload)

    def _finish_turn_trace(self, turn_index: int) -> None:
        """清理已经完成输出的轮次追踪状态。"""

        self._turn_traces.pop(turn_index, None)

    def _get_turn_trace(self, turn_index: int) -> _TurnLatencyTrace:
        """获取当前轮次的追踪状态，缺失时兜底创建。"""

        trace = self._turn_traces.get(turn_index)
        if trace is not None:
            return trace
        started_at = time.perf_counter()
        trace = _TurnLatencyTrace(
            turn_index=turn_index,
            inference_started_at=started_at,
            llm_cycle_index=1,
            llm_cycle_started_at=started_at,
        )
        self._turn_traces[turn_index] = trace
        return trace

    @staticmethod
    def _chunk_text(chunk: llm.ChatChunk | str) -> str:
        """从 LiveKit ChatChunk 中提取增量文本。"""

        if isinstance(chunk, str):
            return chunk
        delta = getattr(chunk, "delta", None)
        content = getattr(delta, "content", None) if delta is not None else None
        return content or ""

    @staticmethod
    def _elapsed_ms(start: float) -> float:
        """返回从 start 到当前的毫秒耗时。"""

        return round((time.perf_counter() - start) * 1000.0, 1)

    @staticmethod
    def _elapsed_ms_between(start: float, end: float) -> float:
        """返回两个时间点之间的毫秒差。"""

        return round((end - start) * 1000.0, 1)

    @staticmethod
    def _elapsed_ms_since(start: float | None, end: float) -> float | None:
        """返回从可选起点到指定终点的毫秒差。"""

        if start is None:
            return None
        return round((end - start) * 1000.0, 1)
