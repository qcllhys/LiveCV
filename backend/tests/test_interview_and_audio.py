from __future__ import annotations

import httpx
import pytest

from app.interview import answer_interview, interview_report, start_interview
from app.llm import model_gateway
from app.main import app
from app.reports import interview_markdown


def test_mock_interview_to_report(candidate: dict) -> None:
    session = start_interview(candidate["id"], "ai_interviewer", 2)
    assert session["progress"] == {"answered": 0, "total": 2}

    for _ in range(2):
        session = answer_interview(
            session["id"],
            "我负责设计和实现核心接口。首先明确目标，然后比较两个方案并完成测试，"
            "最终把响应延迟降低 30%，测试覆盖率提升到 85%。",
        )

    assert session["status"] == "completed"
    report = interview_report(session["id"])
    assert report["answered_count"] == 2
    assert "LiveCV 模拟面试报告" in interview_markdown(candidate, report)


@pytest.mark.asyncio
async def test_audio_returns_clear_message_without_asr_key() -> None:
    with pytest.raises(RuntimeError, match="ASR"):
        await model_gateway.transcribe("answer.webm", b"not-real-audio", "audio/webm")


@pytest.mark.asyncio
async def test_chinese_candidate_report_download_header(candidate: dict) -> None:
    session = start_interview(candidate["id"], "ai_interviewer", 1)
    answer_interview(session["id"], "我负责核心设计并完成测试，最终将延迟降低 30%。")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(f"/api/interviews/{session['id']}/report.md")
    assert response.status_code == 200
    disposition = response.headers["content-disposition"]
    assert "filename*=UTF-8''" in disposition
    assert "%E5%BC%A0%E5%B0%8F%E6%98%8E" in disposition
