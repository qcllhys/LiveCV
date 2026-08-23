"""集中读取环境变量。

初学者提示：配置只在这里读取，业务代码不要直接散落 ``os.getenv``。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _bool_env(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    """应用运行配置。"""

    app_name: str = "LiveCV API"
    database_path: Path = Path(
        os.getenv("LIVECV_DATABASE_PATH", "~/.LiveCV/v1.3/livecv.db")
    ).expanduser()
    responsibility_dir: Path = Path(
        os.getenv("LIVECV_RESPONSIBILITY_DIR", "~/.LiveCV/v1.3/responsibility")
    ).expanduser()
    cors_origins: tuple[str, ...] = tuple(
        origin.strip()
        for origin in os.getenv(
            "LIVECV_CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"
        ).split(",")
        if origin.strip()
    )

    # LLM、Embedding 和 ASR 均使用 OpenAI 兼容协议，可接 OpenAI、Qwen、
    # DeepSeek、MiniMax 或本地 vLLM。未配置密钥时，规则引擎仍可完整运行。
    llm_api_key: str = os.getenv("LIVECV_LLM_API_KEY", "")
    llm_base_url: str = os.getenv("LIVECV_LLM_BASE_URL", "https://api.openai.com/v1")
    llm_model: str = os.getenv("LIVECV_LLM_MODEL", "gpt-4.1-mini")
    embedding_model: str = os.getenv("LIVECV_EMBEDDING_MODEL", "text-embedding-3-small")
    asr_provider: str = os.getenv(
        "LIVECV_ASR_PROVIDER",
        "openai_transcriptions" if os.getenv("LIVECV_LLM_API_KEY") else "browser",
    )
    asr_base_url: str = os.getenv(
        "LIVECV_ASR_BASE_URL",
        os.getenv("LIVECV_LLM_BASE_URL", "https://api.openai.com/v1"),
    )
    asr_api_key: str = os.getenv(
        "LIVECV_ASR_API_KEY", os.getenv("LIVECV_LLM_API_KEY", "")
    )
    asr_model: str = os.getenv("LIVECV_ASR_MODEL", "whisper-1")
    tts_provider: str = os.getenv("LIVECV_TTS_PROVIDER", "browser")
    tts_base_url: str = os.getenv(
        "LIVECV_TTS_BASE_URL",
        os.getenv("LIVECV_LLM_BASE_URL", "https://api.openai.com/v1"),
    )
    tts_api_key: str = os.getenv(
        "LIVECV_TTS_API_KEY", os.getenv("LIVECV_LLM_API_KEY", "")
    )
    tts_model: str = os.getenv("LIVECV_TTS_MODEL", "gpt-4o-mini-tts")
    tts_voice: str = os.getenv("LIVECV_TTS_VOICE", "alloy")
    enable_embeddings: bool = _bool_env("LIVECV_ENABLE_EMBEDDINGS")
    request_timeout: float = float(os.getenv("LIVECV_REQUEST_TIMEOUT", "60"))
    agent_concurrency: int = max(1, int(os.getenv("LIVECV_AGENT_CONCURRENCY", "3")))
    # 默认不信任客户端自己填写的责任人请求头。只有前置可信网关
    # 已验证用户、删除外部同名头并重新注入时，才能显式开启。
    trust_principal_header: bool = _bool_env("LIVECV_TRUST_PRINCIPAL_HEADER")


settings = Settings()
