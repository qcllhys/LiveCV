from __future__ import annotations

import io

import httpx
import pytest
from fastapi import HTTPException, UploadFile
from pydantic import ValidationError

from app.main import _read_upload_limited, app
from app.models import CandidateCreate, ChatRequest, KnowledgeDocument
from app.resume_rag import search


def test_request_models_strip_whitespace_and_reject_blank_or_oversized_text() -> None:
    request = CandidateCreate(
        name="  张小明  ",
        target_role="  后端工程师  ",
        resume_text="  这是一份包含足够事实信息的虚构候选人简历内容。  ",
    )
    assert request.name == "张小明"
    assert request.target_role == "后端工程师"

    with pytest.raises(ValidationError):
        ChatRequest(question="   ")
    with pytest.raises(ValidationError):
        KnowledgeDocument(title="补充材料", content="x" * 1_000_001)


@pytest.mark.asyncio
async def test_upload_reader_stops_at_limit() -> None:
    accepted = UploadFile(file=io.BytesIO(b"12345"), filename="resume.txt")
    assert await _read_upload_limited(accepted, 5, label="文件") == b"12345"

    rejected = UploadFile(file=io.BytesIO(b"123456"), filename="resume.txt")
    with pytest.raises(HTTPException) as caught:
        await _read_upload_limited(rejected, 5, label="文件")
    assert caught.value.status_code == 413


@pytest.mark.asyncio
async def test_embedding_failure_falls_back_to_fts5(candidate: dict, monkeypatch) -> None:
    async def fail_embedding(_: list[str]) -> list[list[float]]:
        raise httpx.ConnectError("embedding provider unavailable")

    monkeypatch.setattr("app.resume_rag.model_gateway.embed", fail_embedding)
    results = await search(candidate["id"], "FastAPI RAG", limit=3)
    assert results
    assert all(item["score"] >= 0 for item in results)


@pytest.mark.asyncio
async def test_health_does_not_expose_database_path() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/health")
    assert response.status_code == 200
    assert response.json()["database"] == "ready"
    assert ":\\" not in response.text
