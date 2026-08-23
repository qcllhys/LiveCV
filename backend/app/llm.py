"""统一的 LLM、Embedding、ASR 与 TTS 模型网关。

每次请求读取 SQLite 中的最新运行时配置，因此在 WebUI 保存后无需重启后端。
所有外部请求仍集中在本文件，业务模块不感知具体服务商。
"""

from __future__ import annotations

import base64
import binascii
import io
import json
import time
import wave
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx

from .config import settings
from .runtime_models import load_runtime_model_settings


@dataclass(frozen=True)
class SpeechResult:
    content: bytes
    content_type: str


def _endpoint(base_url: str, path: str) -> str:
    clean = base_url.rstrip("/")
    normalized_path = path.strip("/")
    if clean.endswith(f"/{normalized_path}"):
        return clean
    return f"{clean}/{normalized_path}"


def _headers(api_key: str, *, json_content: bool = True) -> dict[str, str]:
    headers: dict[str, str] = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
        # 部分国内 OpenAI 兼容服务使用 api-key，同时发送可扩大兼容范围。
        headers["api-key"] = api_key
    if json_content:
        headers["Content-Type"] = "application/json"
    return headers


def _extract_message_text(payload: dict[str, Any]) -> str:
    direct = payload.get("text")
    if isinstance(direct, str):
        return direct.strip()
    try:
        content = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return ""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        return "".join(
            str(item.get("text", ""))
            for item in content
            if isinstance(item, dict)
        ).strip()
    return ""


def _audio_data_url(content: bytes, content_type: str) -> str:
    mime = (content_type or "audio/webm").split(";", 1)[0].strip()
    encoded = base64.b64encode(content).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def _silent_wav() -> bytes:
    """生成用于 ASR 连通测试的 400ms 静音 WAV。"""

    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b"\0\0" * 6400)
    return output.getvalue()


class ModelGateway:
    @property
    def enabled(self) -> bool:
        return (
            load_runtime_model_settings()["llm"]["provider"]
            == "openai_compatible"
        )

    @property
    def asr_enabled(self) -> bool:
        return load_runtime_model_settings()["asr"]["provider"] != "browser"

    @property
    def tts_enabled(self) -> bool:
        return load_runtime_model_settings()["tts"]["provider"] != "browser"

    async def chat(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.2,
    ) -> str | None:
        config = load_runtime_model_settings()["llm"]
        if config["provider"] == "local_rules":
            return None
        payload = {
            "model": config["model"],
            "messages": messages,
            "temperature": temperature,
        }
        async with httpx.AsyncClient(
            timeout=settings.request_timeout, follow_redirects=True
        ) as client:
            response = await client.post(
                _endpoint(config["base_url"], "chat/completions"),
                headers=_headers(config["api_key"]),
                json=payload,
            )
            response.raise_for_status()
            data = response.json()
        text = _extract_message_text(data)
        if not text:
            raise RuntimeError("LLM 返回了空内容")
        return text

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.2,
    ) -> AsyncIterator[str]:
        config = load_runtime_model_settings()["llm"]
        if config["provider"] == "local_rules":
            return
        payload = {
            "model": config["model"],
            "messages": messages,
            "temperature": temperature,
            "stream": True,
        }
        async with httpx.AsyncClient(
            timeout=settings.request_timeout, follow_redirects=True
        ) as client:
            async with client.stream(
                "POST",
                _endpoint(config["base_url"], "chat/completions"),
                headers=_headers(config["api_key"]),
                json=payload,
            ) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    raw = line.removeprefix("data:").strip()
                    if raw == "[DONE]":
                        break
                    try:
                        data = json.loads(raw)
                        delta = data["choices"][0]["delta"].get("content", "")
                    except (json.JSONDecodeError, KeyError, IndexError, TypeError):
                        continue
                    if delta:
                        yield delta

    async def embed(self, texts: list[str]) -> list[list[float]] | None:
        config = load_runtime_model_settings()["llm"]
        if (
            config["provider"] == "local_rules"
            or not settings.enable_embeddings
            or not texts
        ):
            return None
        payload = {"model": settings.embedding_model, "input": texts}
        async with httpx.AsyncClient(
            timeout=settings.request_timeout, follow_redirects=True
        ) as client:
            response = await client.post(
                _endpoint(config["base_url"], "embeddings"),
                headers=_headers(config["api_key"]),
                json=payload,
            )
            response.raise_for_status()
            data: dict[str, Any] = response.json()
        ordered = sorted(data["data"], key=lambda item: item["index"])
        return [item["embedding"] for item in ordered]

    async def transcribe(
        self,
        filename: str,
        content: bytes,
        content_type: str,
        *,
        allow_empty: bool = False,
    ) -> str:
        config = load_runtime_model_settings()["asr"]
        provider = config["provider"]
        if provider == "browser":
            raise RuntimeError(
                "当前 ASR 使用浏览器实时识别；如需录音或上传音频，"
                "请在模型设置中选择服务端 ASR。"
            )

        async with httpx.AsyncClient(
            timeout=settings.request_timeout, follow_redirects=True
        ) as client:
            if provider == "openai_transcriptions":
                response = await client.post(
                    _endpoint(config["base_url"], "audio/transcriptions"),
                    headers=_headers(config["api_key"], json_content=False),
                    files={
                        "file": (
                            filename,
                            content,
                            content_type or "application/octet-stream",
                        )
                    },
                    data={"model": config["model"]},
                )
            else:
                data_url = _audio_data_url(content, content_type)
                if provider == "chat_input_audio":
                    audio_item = {
                        "type": "input_audio",
                        "input_audio": {"data": data_url},
                    }
                else:
                    audio_item = {
                        "type": "audio_url",
                        "audio_url": {"url": data_url},
                    }
                response = await client.post(
                    _endpoint(config["base_url"], "chat/completions"),
                    headers=_headers(config["api_key"]),
                    json={
                        "model": config["model"],
                        "messages": [
                            {
                                "role": "user",
                                "content": [
                                    {
                                        "type": "text",
                                        "text": "请准确转录音频，只输出转录文字。",
                                    },
                                    audio_item,
                                ],
                            }
                        ],
                        "stream": False,
                        "temperature": 0.01,
                    },
                )
            response.raise_for_status()
            payload = response.json()

        text = _extract_message_text(payload)
        if not text and not allow_empty:
            raise RuntimeError("ASR 返回了空转写")
        return text

    async def synthesize(self, text: str) -> SpeechResult:
        config = load_runtime_model_settings()["tts"]
        provider = config["provider"]
        if provider == "browser":
            raise RuntimeError("当前 TTS 使用浏览器本地朗读")

        async with httpx.AsyncClient(
            timeout=settings.request_timeout, follow_redirects=True
        ) as client:
            if provider == "openai_speech":
                response = await client.post(
                    _endpoint(config["base_url"], "audio/speech"),
                    headers=_headers(config["api_key"]),
                    json={
                        "model": config["model"],
                        "input": text,
                        "voice": config["voice"],
                        "response_format": "mp3",
                    },
                )
                response.raise_for_status()
                if not response.content:
                    raise RuntimeError("TTS 返回了空音频")
                return SpeechResult(
                    response.content,
                    response.headers.get("content-type", "audio/mpeg"),
                )

            response = await client.post(
                _endpoint(config["base_url"], "chat/completions"),
                headers=_headers(config["api_key"]),
                json={
                    "model": config["model"],
                    "messages": [
                        {
                            "role": "user",
                            "content": "请用自然、清晰、适合中文面试的语气朗读。",
                        },
                        {"role": "assistant", "content": text},
                    ],
                    "audio": {"format": "wav", "voice": config["voice"]},
                },
            )
            response.raise_for_status()
            payload = response.json()
        try:
            audio_base64 = payload["choices"][0]["message"]["audio"]["data"]
        except (KeyError, IndexError, TypeError) as error:
            raise RuntimeError("TTS 响应中没有音频数据") from error
        try:
            audio_content = base64.b64decode(audio_base64, validate=True)
        except (binascii.Error, TypeError, ValueError) as error:
            raise RuntimeError("TTS 返回的音频编码无效") from error
        if not audio_content:
            raise RuntimeError("TTS 返回了空音频")
        return SpeechResult(audio_content, "audio/wav")

    async def test_service(self, service: str) -> dict[str, Any]:
        started = time.perf_counter()
        if service not in {"llm", "asr", "tts"}:
            raise ValueError(f"未知模型服务：{service}")
        config = load_runtime_model_settings()[service]
        provider = config["provider"]
        if provider in {"local_rules", "browser"}:
            detail = "本地模式可用，不需要外部 API"
        elif service == "llm":
            await self.chat(
                [
                    {
                        "role": "user",
                        "content": "这是连通性测试，请只回复 OK。",
                    }
                ],
                temperature=0,
            )
            detail = "LLM 返回正常"
        elif service == "asr":
            await self.transcribe(
                "livecv-test.wav",
                _silent_wav(),
                "audio/wav",
                allow_empty=True,
            )
            detail = "ASR 接口响应正常"
        elif service == "tts":
            result = await self.synthesize("LiveCV 语音配置测试成功。")
            detail = f"TTS 返回 {len(result.content)} 字节音频"
        return {
            "service": service,
            "ok": True,
            "provider": provider,
            "model": config["model"],
            "latency_ms": round((time.perf_counter() - started) * 1000),
            "detail": detail,
        }


model_gateway = ModelGateway()
