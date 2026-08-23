from __future__ import annotations

import pytest

from app.candidate_agent import create_candidate, stream_candidate_answer
from app.resume_rag import add_document, list_chunks, search


@pytest.mark.asyncio
async def test_create_candidate_builds_isolated_knowledge(candidate: dict) -> None:
    assert candidate["name"] == "张小明"
    assert candidate["chunk_count"] >= 2
    assert "FastAPI" in candidate["profile"]["skills"]
    chunks = list_chunks(candidate["id"])
    assert len(chunks) == candidate["chunk_count"]
    assert any("RAG" in item["content"] for item in chunks)


@pytest.mark.asyncio
async def test_search_never_crosses_candidate_database(candidate: dict) -> None:
    other = await create_candidate(
        "李同学\n项目经历\n我使用 Java Spring 开发订单平台，优化 Redis 缓存命中率 20%。",
        name="李同学",
        target_role="Java 工程师",
    )

    results = await search(candidate["id"], "RAG FastAPI", limit=10)
    assert all("Spring" not in item["content"] for item in results)
    other_results = await search(other["id"], "Spring Redis", limit=10)
    assert all("LiveCV" not in item["content"] for item in other_results)


@pytest.mark.asyncio
async def test_candidate_chat_stream_contains_trace_and_evidence(candidate: dict) -> None:
    events = [
        event
        async for event in stream_candidate_answer(candidate["id"], "你在 LiveCV 项目中做了什么？")
    ]
    event_types = {event["type"] for event in events}
    assert {"session", "trace", "evidence", "delta", "done"} <= event_types
    assert "简历" in next(event["answer"] for event in events if event["type"] == "done")


@pytest.mark.asyncio
async def test_supporting_document_is_searchable(candidate: dict) -> None:
    count = await add_document(candidate["id"], "项目复盘", "压测使用 k6，峰值达到每秒 1200 请求。")
    assert count == 1
    assert any(item["source"] == "supporting" for item in list_chunks(candidate["id"]))
    results = await search(candidate["id"], "k6 1200", limit=1)
    assert results[0]["source"] == "supporting"


@pytest.mark.asyncio
async def test_markdown_heading_is_not_mistaken_for_candidate_name() -> None:
    created = await create_candidate(
        "# 王小雨\n\n## 项目经历\n我负责设计和实现订单服务，并将接口延迟降低 30%。"
    )
    assert created["name"] == "王小雨"
