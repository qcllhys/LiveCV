"""挂断后把当前通话压缩为 per-KB history.jsonl。"""

from __future__ import annotations

import logging

from openai import AsyncOpenAI

from livecv.config.settings import ContextModelSettings
from livecv.context.store import ContextStore

logger = logging.getLogger("agent.context.history")


class HistoryCompactor:
    """使用独立 Context Model 整理当前通话历史。"""

    def __init__(self, *, store: ContextStore, settings: ContextModelSettings) -> None:
        """绑定存储和模型配置。"""

        self.store = store
        self.settings = settings

    async def compact_after_call(self, *, kb_id: str, kb_name: str) -> dict:
        """读取当前通话消息，压缩成一条 history 记录。"""

        messages = self.store.read_messages()
        if not messages:
            return {"updated": False, "reason": "empty_session"}
        if not self.settings.api_key:
            return {"updated": False, "reason": "missing_context_model_api_key", "message_count": len(messages)}

        session_text, truncated = self._format_messages(messages, max_chars=self.settings.max_session_chars)
        prompt = "\n\n".join(
            [
                f"# 当前知识库\nkb_id: {kb_id}\nkb_name: {kb_name}",
                f"# SOUL.md\n{self.store.read_soul().strip()}",
                f"# 当前知识库概览\n{self.store.read_knowledge_overview(kb_id).strip()}",
                f"# 已有 history 最近记录\n{self._format_existing_history(kb_id)}",
                f"# 本次通话消息\n{session_text}",
            ]
        )
        try:
            client = AsyncOpenAI(
                api_key=self.settings.api_key,
                base_url=self.settings.base_url,
                timeout=max(self.settings.timeout_ms, 1000) / 1000.0,
            )
            response = await client.chat.completions.create(
                model=self.settings.model,
                messages=[
                    {"role": "system", "content": self.store.read_history_compress_prompt()},
                    {"role": "user", "content": prompt},
                ],
                temperature=self.settings.temperature,
                max_tokens=self.settings.max_tokens,
            )
            content = self._clean_model_text(response.choices[0].message.content or "")
            if not content or content.strip().upper() == "NO_HISTORY":
                return {
                    "updated": False,
                    "reason": "no_history_value",
                    "message_count": len(messages),
                    "session_truncated": truncated,
                }
            record = self.store.append_history(kb_id, content)
            return {
                "updated": True,
                "reason": "appended",
                "record": record,
                "message_count": len(messages),
                "session_truncated": truncated,
            }
        except Exception as exc:
            logger.warning("history.compact_failed", extra={"kb_id": kb_id, "error": str(exc)})
            return {
                "updated": False,
                "reason": "context_model_failed",
                "error": f"{type(exc).__name__}: {exc}",
                "message_count": len(messages),
                "session_truncated": truncated,
            }

    def _format_existing_history(self, kb_id: str) -> str:
        """格式化最近历史，帮助模型避免重复记录。"""

        history = self.store.read_history(kb_id, limit=self.settings.history_reference_limit)
        if not history:
            return "无。"
        lines: list[str] = []
        for item in history:
            content = str(item.get("content") or "").strip()
            if content:
                lines.append(f"[{item.get('cursor')}] {item.get('timestamp')}\n{content}")
        return "\n\n".join(lines) if lines else "无。"

    @staticmethod
    def _format_messages(messages: list[dict], *, max_chars: int) -> tuple[str, bool]:
        """把当前通话消息格式化给压缩模型。"""

        lines: list[str] = []
        for message in messages:
            role = str(message.get("role") or "?")
            content = str(message.get("content") or "").strip()
            if content:
                lines.append(f"{role}: {content}")
        text = "\n".join(lines)
        if max_chars <= 0 or len(text) <= max_chars:
            return text, False
        marker = "【前文过长，已保留最近通话消息用于 history 压缩】\n"
        budget = max(max_chars - len(marker), 1)
        return marker + text[-budget:].lstrip(), True

    @staticmethod
    def _clean_model_text(text: str) -> str:
        """清理模型输出中的代码块包裹。"""

        content = text.strip()
        if content.startswith("```"):
            lines = content.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            content = "\n".join(lines).strip()
        return content
