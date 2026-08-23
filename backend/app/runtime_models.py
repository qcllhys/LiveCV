"""可由 WebUI 修改的模型运行时配置。

环境变量只作为首次启动默认值；用户在界面保存后，配置写入用户数据目录中的
SQLite。对外接口永远不返回明文密钥。
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any
from urllib.parse import urlparse

from .config import settings
from .database import get_app_setting, set_app_setting

RUNTIME_MODEL_KEY = "runtime_model_config_v1"
MASKED_SECRET = "••••••••"

PROVIDER_OPTIONS: dict[str, list[dict[str, str]]] = {
    "llm": [
        {
            "id": "local_rules",
            "label": "本地规则引擎",
            "description": "不发送数据到外部服务，使用证据模板完成回答。",
        },
        {
            "id": "openai_compatible",
            "label": "OpenAI 兼容接口",
            "description": "适用于 OpenAI、Qwen、DeepSeek、MiniMax 和本地 vLLM。",
        },
    ],
    "asr": [
        {
            "id": "browser",
            "label": "浏览器实时识别",
            "description": "不保存密钥；由 Chrome / Edge Web Speech 完成实时转写。",
        },
        {
            "id": "openai_transcriptions",
            "label": "OpenAI 音频转写",
            "description": "multipart 请求 /audio/transcriptions，适用于 Whisper 类接口。",
        },
        {
            "id": "chat_audio_url",
            "label": "Chat audio_url",
            "description": "把音频 Data URL 发送到 /chat/completions。",
        },
        {
            "id": "chat_input_audio",
            "label": "Chat input_audio",
            "description": "兼容 MiMo 等使用 input_audio 的多模态接口。",
        },
    ],
    "tts": [
        {
            "id": "browser",
            "label": "浏览器本地朗读",
            "description": "零配置、低延迟，使用系统自带中文音色。",
        },
        {
            "id": "openai_speech",
            "label": "OpenAI Speech",
            "description": "请求 /audio/speech，适用于 OpenAI 兼容 TTS。",
        },
        {
            "id": "chat_audio",
            "label": "Chat 音频输出",
            "description": "兼容通过 /chat/completions 返回 base64 音频的服务。",
        },
    ],
}

MODEL_SUGGESTIONS = {
    "llm": [
        "gpt-4.1-mini",
        "gpt-4o-mini",
        "qwen-plus",
        "qwen-max",
        "deepseek-chat",
    ],
    "asr": [
        "whisper-1",
        "gpt-4o-mini-transcribe",
        "qwen2-audio",
        "mimo-v2.5-asr",
    ],
    "tts": [
        "gpt-4o-mini-tts",
        "tts-1",
        "mimo-v2.5-tts",
    ],
    "voices": ["alloy", "coral", "nova", "shimmer", "echo"],
}

_ALLOWED_PROVIDERS = {
    key: {item["id"] for item in values} for key, values in PROVIDER_OPTIONS.items()
}


def _environment_defaults() -> dict[str, dict[str, str]]:
    return {
        "llm": {
            "provider": (
                "openai_compatible" if settings.llm_api_key else "local_rules"
            ),
            "base_url": settings.llm_base_url,
            "api_key": settings.llm_api_key,
            "model": settings.llm_model,
            "voice": "",
        },
        "asr": {
            "provider": settings.asr_provider,
            "base_url": settings.asr_base_url,
            "api_key": settings.asr_api_key,
            "model": settings.asr_model,
            "voice": "",
        },
        "tts": {
            "provider": settings.tts_provider,
            "base_url": settings.tts_base_url,
            "api_key": settings.tts_api_key,
            "model": settings.tts_model,
            "voice": settings.tts_voice,
        },
    }


def _clean_text(value: Any, *, limit: int = 4096) -> str:
    return str(value or "").strip()[:limit]


def _is_http_url(value: str) -> bool:
    parsed = urlparse(value)
    return (
        parsed.scheme in {"http", "https"}
        and bool(parsed.netloc)
        and bool(parsed.hostname)
        and not parsed.username
        and not parsed.password
        and not parsed.query
        and not parsed.fragment
    )


def _validate_service(kind: str, service: dict[str, str]) -> None:
    provider = service["provider"]
    if provider not in _ALLOWED_PROVIDERS[kind]:
        raise ValueError(f"{kind} provider 不受支持：{provider}")
    if provider in {"local_rules", "browser"}:
        return
    if not service["base_url"] or not _is_http_url(service["base_url"]):
        raise ValueError(f"{kind.upper()} Base URL 必须是有效的 http(s) 地址")
    if not service["model"]:
        raise ValueError(f"{kind.upper()} 模型名称不能为空")
    if kind == "tts" and not service["voice"]:
        raise ValueError("TTS 音色不能为空")


def load_runtime_model_settings() -> dict[str, dict[str, str]]:
    """合并环境默认值与 WebUI 保存值。"""

    defaults = _environment_defaults()
    merged = deepcopy(defaults)
    stored = get_app_setting(RUNTIME_MODEL_KEY, {})
    if isinstance(stored, dict):
        for kind in ("llm", "asr", "tts"):
            section = stored.get(kind)
            if not isinstance(section, dict):
                continue
            for field in ("provider", "base_url", "api_key", "model", "voice"):
                if field in section and isinstance(section[field], str):
                    merged[kind][field] = section[field].strip()
    for kind in ("llm", "asr", "tts"):
        if merged[kind]["provider"] not in _ALLOWED_PROVIDERS[kind]:
            safe_provider = defaults[kind]["provider"]
            merged[kind]["provider"] = (
                safe_provider
                if safe_provider in _ALLOWED_PROVIDERS[kind]
                else ("local_rules" if kind == "llm" else "browser")
            )
    return merged


def update_runtime_model_settings(
    updates: dict[str, Any],
) -> dict[str, dict[str, str]]:
    """校验并持久化模型配置，空密钥表示保留原值。"""

    current = load_runtime_model_settings()
    merged = deepcopy(current)
    for kind in ("llm", "asr", "tts"):
        section = updates.get(kind)
        if not isinstance(section, dict):
            continue
        for field in ("provider", "base_url", "model", "voice"):
            if field in section:
                merged[kind][field] = _clean_text(section[field])
        submitted_secret = section.get("api_key")
        if section.get("clear_api_key") is True:
            merged[kind]["api_key"] = ""
        elif isinstance(submitted_secret, str):
            clean_secret = submitted_secret.strip()
            if clean_secret and MASKED_SECRET not in clean_secret:
                merged[kind]["api_key"] = clean_secret[:8192]
        _validate_service(kind, merged[kind])

    set_app_setting(RUNTIME_MODEL_KEY, merged)
    return merged


def mask_secret(value: str) -> str:
    clean = value.strip()
    if not clean:
        return ""
    if len(clean) <= 8:
        return MASKED_SECRET
    return f"{clean[:3]}{MASKED_SECRET}{clean[-4:]}"


def public_model_settings(
    config: dict[str, dict[str, str]] | None = None,
) -> dict[str, Any]:
    """生成前端可安全展示的配置与选项。"""

    config = config or load_runtime_model_settings()
    public_config: dict[str, dict[str, Any]] = {}
    status: dict[str, dict[str, Any]] = {}
    for kind, service in config.items():
        local_mode = service["provider"] in {"local_rules", "browser"}
        configured = local_mode or bool(service["base_url"] and service["model"])
        public_config[kind] = {
            "provider": service["provider"],
            "base_url": service["base_url"],
            "model": service["model"],
            "voice": service["voice"],
            "api_key": "",
            "api_key_set": bool(service["api_key"]),
            "api_key_masked": mask_secret(service["api_key"]),
            "clear_api_key": False,
        }
        status[kind] = {
            "configured": configured,
            "local": local_mode,
            "label": (
                "本地模式"
                if local_mode
                else (service["model"] or "尚未配置")
            ),
        }
    return {
        "config": public_config,
        "options": {
            kind: {
                "providers": PROVIDER_OPTIONS[kind],
                "models": MODEL_SUGGESTIONS[kind],
            }
            for kind in ("llm", "asr", "tts")
        }
        | {"voices": MODEL_SUGGESTIONS["voices"]},
        "status": status,
        "storage": "SQLite 本地配置（文件权限 600）；API Key 仅返回脱敏状态",
    }
