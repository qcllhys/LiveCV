from __future__ import annotations

import httpx
import pytest

from app.database import set_app_setting
from app.llm import model_gateway
from app.main import app
from app.runtime_models import (
    MASKED_SECRET,
    RUNTIME_MODEL_KEY,
    load_runtime_model_settings,
    public_model_settings,
    update_runtime_model_settings,
)


def test_runtime_model_settings_persist_and_never_expose_secret() -> None:
    update_runtime_model_settings(
        {
            "llm": {
                "provider": "openai_compatible",
                "base_url": "https://models.example.com/v1",
                "api_key": "test-livecv-production-secret",
                "model": "qwen-plus",
                "voice": "",
            }
        }
    )

    stored = load_runtime_model_settings()
    assert stored["llm"]["model"] == "qwen-plus"
    assert stored["llm"]["api_key"] == "test-livecv-production-secret"
    assert model_gateway.enabled is True

    public = public_model_settings()
    assert public["config"]["llm"]["api_key"] == ""
    assert public["config"]["llm"]["api_key_set"] is True
    assert MASKED_SECRET in public["config"]["llm"]["api_key_masked"]
    assert "production-secret" not in str(public)

    update_runtime_model_settings(
        {
            "llm": {
                "provider": "openai_compatible",
                "base_url": "https://models.example.com/v1",
                "api_key": "",
                "model": "qwen-max",
                "voice": "",
            }
        }
    )
    updated = load_runtime_model_settings()
    assert updated["llm"]["model"] == "qwen-max"
    assert updated["llm"]["api_key"] == "test-livecv-production-secret"

    update_runtime_model_settings(
        {"llm": {"provider": "local_rules", "clear_api_key": True}}
    )
    assert load_runtime_model_settings()["llm"]["api_key"] == ""


def test_runtime_model_settings_reject_invalid_remote_url() -> None:
    with pytest.raises(ValueError, match="Base URL"):
        update_runtime_model_settings(
            {
                "asr": {
                    "provider": "chat_audio_url",
                    "base_url": "file:///tmp/not-an-api",
                    "api_key": "",
                    "model": "qwen2-audio",
                    "voice": "",
                }
            }
        )

    with pytest.raises(ValueError, match="Base URL"):
        update_runtime_model_settings(
            {
                "llm": {
                    "provider": "openai_compatible",
                    "base_url": "https://models.example.com/v1?token=unsafe",
                    "api_key": "",
                    "model": "qwen-plus",
                    "voice": "",
                }
            }
        )


def test_corrupted_provider_falls_back_to_safe_local_mode() -> None:
    set_app_setting(
        RUNTIME_MODEL_KEY,
        {
            "llm": {"provider": "unknown-provider"},
            "asr": {"provider": "removed-asr-adapter"},
        },
    )
    loaded = load_runtime_model_settings()
    assert loaded["llm"]["provider"] == "local_rules"
    assert loaded["asr"]["provider"] == "browser"


@pytest.mark.asyncio
async def test_local_model_services_have_zero_config_health_check() -> None:
    update_runtime_model_settings(
        {
            "llm": {"provider": "local_rules"},
            "asr": {"provider": "browser"},
        }
    )
    llm = await model_gateway.test_service("llm")
    asr = await model_gateway.test_service("asr")

    assert llm["ok"] is True
    assert llm["provider"] == "local_rules"
    assert asr["ok"] is True
    assert asr["provider"] == "browser"


@pytest.mark.asyncio
async def test_model_settings_http_contract_and_browser_tts_fallback() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:
        saved = await client.put(
            "/api/settings/models",
            json={
                "llm": {
                    "provider": "openai_compatible",
                    "base_url": "https://models.example.com/v1",
                    "api_key": "test-http-contract-secret",
                    "model": "qwen-plus",
                    "voice": "",
                }
            },
        )
        assert saved.status_code == 200
        assert saved.json()["config"]["llm"]["api_key"] == ""
        assert "http-contract-secret" not in saved.text

        local_test = await client.post(
            "/api/settings/models/test",
            json={"service": "asr"},
        )
        assert local_test.status_code == 200
        assert local_test.json()["ok"] is True

        speech = await client.post(
            "/api/audio/speech",
            json={"text": "测试浏览器 TTS 降级"},
        )
        assert speech.status_code == 503
        assert "浏览器本地朗读" in speech.json()["detail"]
