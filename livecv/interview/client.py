"""LiveCV 面试编排服务客户端。"""

from __future__ import annotations

import json
from collections.abc import AsyncIterable
from typing import Any
from urllib.parse import quote

import aiohttp


class InterviewClientError(RuntimeError):
    """面试服务请求失败。"""


class InterviewClient:
    """调用面试编排服务，并把候选人回答以文本增量返回。"""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str = "",
        timeout_s: float = 45.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key.strip()
        self.timeout = aiohttp.ClientTimeout(total=timeout_s, connect=min(timeout_s, 5.0))

    async def create_candidate(self, payload: dict[str, Any]) -> dict[str, Any]:
        """根据简历创建受事实约束的候选人。"""

        return await self._json_request("POST", "/api/v1/candidates", payload)

    async def list_candidates(self) -> dict[str, Any]:
        """列出已生成候选人。"""

        return await self._json_request("GET", "/api/v1/candidates")

    async def start_candidate_interview(
        self,
        *,
        candidate_id: str,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        """创建用户担任面试官的实时面试会话。"""

        payload: dict[str, Any] = {"candidateId": candidate_id}
        if session_id:
            payload["sessionId"] = session_id
        return await self._json_request("POST", "/api/v1/candidate-interviews", payload)

    async def finish_candidate_interview(self, session_id: str) -> dict[str, Any]:
        """结束候选人面试会话。"""

        safe_id = quote(session_id, safe="")
        return await self._json_request(
            "POST",
            f"/api/v1/candidate-interviews/{safe_id}/finish",
            {},
        )

    async def stream_candidate_answer(
        self,
        *,
        session_id: str,
        question: str,
        evidence: str = "",
        model: str = "",
    ) -> AsyncIterable[str]:
        """以 SSE 消费候选人回答，直接喂给 LiveKit 流式 TTS。"""

        safe_id = quote(session_id, safe="")
        url = f"{self.base_url}/api/v1/candidate-interviews/{safe_id}/turn/stream"
        payload = {"question": question, "evidence": evidence, "model": model or None}
        headers = self._headers()
        headers["Content-Type"] = "application/json"
        try:
            async with aiohttp.ClientSession(timeout=self.timeout) as session:
                async with session.post(url, json=payload, headers=headers) as response:
                    if response.status != 200:
                        body = await response.text()
                        raise InterviewClientError(
                            f"面试服务返回 {response.status}: {body[:300]}"
                        )
                    buffer = ""
                    async for raw_chunk in response.content.iter_any():
                        buffer += raw_chunk.decode("utf-8", errors="replace")
                        while "\n\n" in buffer:
                            frame, buffer = buffer.split("\n\n", 1)
                            for line in frame.splitlines():
                                if not line.startswith("data: "):
                                    continue
                                data = line[6:].strip()
                                if data == "[DONE]":
                                    return
                                try:
                                    event = json.loads(data)
                                except json.JSONDecodeError:
                                    continue
                                if event.get("type") == "text_delta" and event.get("content"):
                                    yield str(event["content"])
                                elif event.get("type") == "error":
                                    raise InterviewClientError(str(event.get("message") or "候选人生成失败"))
        except aiohttp.ClientError as exc:
            raise InterviewClientError(f"无法连接面试服务: {exc}") from exc

    async def _json_request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        kwargs: dict[str, Any] = {"headers": self._headers()}
        if payload is not None:
            kwargs["json"] = payload
        try:
            async with aiohttp.ClientSession(timeout=self.timeout) as session:
                async with session.request(method, url, **kwargs) as response:
                    body = await response.text()
                    try:
                        data = json.loads(body)
                    except json.JSONDecodeError as exc:
                        raise InterviewClientError(
                            f"面试服务返回非 JSON 内容: {body[:300]}"
                        ) from exc
                    if response.status >= 400:
                        raise InterviewClientError(str(data.get("error") or body[:300]))
                    return data
        except aiohttp.ClientError as exc:
            raise InterviewClientError(f"无法连接面试服务: {exc}") from exc

    def _headers(self) -> dict[str, str]:
        if not self.api_key:
            return {}
        return {"Authorization": f"Bearer {self.api_key}"}

