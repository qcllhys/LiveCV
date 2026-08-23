from __future__ import annotations

import pytest

from app.candidate_agent import update_candidate
from app.career_tools import ability_radar, analyze_resume, match_jd
from app.diagnosis import diagnose, save_diagnosis
from app.specialists import specialist_team


def test_diagnosis_updates_radar(candidate: dict) -> None:
    question = "请讲讲这个项目的技术方案和架构取舍。"
    answer = (
        "背景是语音问答延迟较高。我负责设计 FastAPI 流式接口，比较了轮询和 SSE，"
        "最终采用 SSE 并增加缓存。上线后首段延迟降低 35%，我也补充了压测和监控。"
    )
    result = diagnose(question, answer)
    save_diagnosis(question, answer, result, candidate["id"])
    assert 0 <= result["score"] <= 100
    assert result["dimension"] in {"技术深度", "系统设计"}
    assert result["analysis_trace"]

    radar = ability_radar(candidate["id"])
    assert any(item["sample_count"] == 1 for item in radar["dimensions"])
    assert len(radar["dimensions"]) == 7


def test_resume_analysis_and_jd_match(candidate: dict) -> None:
    analysis = analyze_resume(candidate["resume_text"])
    assert analysis["sections"]
    assert "overall_score" in analysis

    jd = (
        "负责 RAG 应用开发，要求熟悉 Python、FastAPI、Docker、Redis 和 Kubernetes，"
        "具备系统设计与性能优化经验。"
    )
    update_candidate(candidate["id"], jd_text=jd)
    result = match_jd(candidate["resume_text"], jd)
    assert 0 <= result["coverage"] <= 100
    assert result["matched_keywords"]
    assert result["missing_keywords"]
    assert result["seniority"]


@pytest.mark.asyncio
async def test_specialists_run_in_parallel(candidate: dict) -> None:
    payload = await specialist_team.candidate_overview(candidate)
    assert payload["execution"]["mode"] == "parallel"
    assert "resume_specialist" in payload["agents"]
    assert "radar_specialist" in payload["agents"]
