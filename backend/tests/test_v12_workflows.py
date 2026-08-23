from __future__ import annotations

import httpx
import pytest

from app.candidate_agent import delete_candidate
from app.interview import answer_interview, interview_report, start_interview
from app.main import app
from app.responsibility import responsibility
from app.resume_studio import add_draft_message, create_draft, finalize_draft


@pytest.mark.asyncio
async def test_untrusted_principal_header_is_ignored_by_default() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post(
            "/api/resume-drafts",
            headers={"X-LiveCV-Principal": "spoofed-browser-user"},
            json={"name": "责任头测试", "target_role": "后端工程师"},
        )
        assert created.status_code == 201

        local_drafts = await client.get("/api/resume-drafts")
        assert local_drafts.status_code == 200
        assert created.json()["id"] in {
            item["id"] for item in local_drafts.json()["items"]
        }


@pytest.mark.asyncio
async def test_resume_conversation_creates_candidate_agent_and_rag() -> None:
    draft = create_draft(
        principal_id=responsibility.principal_id,
        target_role="后端开发工程师",
    )
    assert draft["messages"][0]["role"] == "assistant"

    draft = await add_draft_message(
        draft["id"], "我叫王小雨，目标岗位是后端开发工程师，电话 13800138000。"
    )
    draft = await add_draft_message(
        draft["id"], "2023 年至今在示例公司负责 Python API 开发，接口延迟降低 30%。"
    )
    draft = await add_draft_message(
        draft["id"], "主导订单服务重构，使用 FastAPI 和 Redis，将吞吐提升到每秒 1000 请求。"
    )
    assert draft["ready_to_finalize"] is True
    assert "王小雨" in draft["resume_markdown"]

    result = await finalize_draft(draft["id"])
    candidate = result["candidate"]
    assert candidate["chunk_count"] >= 1
    assert responsibility.entity_agents("candidate", candidate["id"])[0]["role"] == "candidate"
    integrity = responsibility.verify()
    assert integrity["valid"] is True
    assert integrity["event_count"] > 0

    retried = await finalize_draft(draft["id"])
    assert retried["candidate"]["id"] == candidate["id"]


def test_job_interview_is_adaptive_and_uses_separate_agents(candidate: dict) -> None:
    session = start_interview(
        candidate["id"],
        "ai_interviewer",
        3,
        interview_type="job",
        jd_text="招聘 AI 应用开发工程师，要求 Python、FastAPI、RAG、系统设计和性能优化经验。",
        difficulty="hard",
        principal_id=responsibility.principal_id,
    )
    assert session["interview_type"] == "job"
    assert {item["role"] for item in session["agents"]} == {"interviewer", "evaluator"}

    updated = answer_interview(session["id"], "我做过。")
    assert updated["latest_diagnosis"]["score"] < 65
    assert "追问" in (updated["current_question"] or "") or "重新" in (
        updated["current_question"] or ""
    )
    report = interview_report(session["id"])
    assert report["interview_type"] == "job"
    assert report["jd_match"] is not None
    assert report["agents"]


def test_resume_interview_honors_requested_question_count(candidate: dict) -> None:
    session = start_interview(candidate["id"], "ai_interviewer", 8)
    assert len(session["questions"]) == 8
    assert session["progress"] == {"answered": 0, "total": 8}


def test_delete_candidate_revokes_agent_mandates(candidate: dict) -> None:
    bindings = responsibility.entity_agents("candidate", candidate["id"])
    mandate_ids = {item["mandate_id"] for item in bindings}
    assert mandate_ids

    delete_candidate(candidate["id"])

    assert responsibility.entity_agents("candidate", candidate["id"]) == []
    assert responsibility.authority is not None
    assert mandate_ids <= responsibility.authority.store.revoked_mandate_ids()
