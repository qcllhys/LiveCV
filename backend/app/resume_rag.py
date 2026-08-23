"""候选人简历 RAG：建库、FTS5 检索和可选向量重排。"""

from __future__ import annotations

import json
import logging
import math
import re
import sqlite3
import uuid
from typing import Any

from .database import connect, decode_json
from .llm import model_gateway
from .resume_parser import ResumeChunk

logger = logging.getLogger(__name__)


async def _safe_embeddings(texts: list[str]) -> list[list[float]] | None:
    """Keep lexical RAG available when an optional embedding service fails."""

    try:
        embeddings = await model_gateway.embed(texts)
    except Exception:
        logger.exception("Embedding request failed; continuing with FTS5 only")
        return None
    if embeddings is None:
        return None
    if len(embeddings) != len(texts) or any(not isinstance(item, list) for item in embeddings):
        logger.warning(
            "Embedding response shape mismatch; continuing with FTS5 only",
            extra={"expected": len(texts), "received": len(embeddings)},
        )
        return None
    return embeddings


def _tokens(text: str) -> list[str]:
    english = re.findall(r"[A-Za-z][A-Za-z0-9_+.#-]{1,}", text)
    chinese = re.findall(r"[\u4e00-\u9fff]{2,8}", text)
    values = [token.lower() for token in english + chinese]
    return list(dict.fromkeys(values))[:16]


def _cosine(left: list[float], right: list[float]) -> float:
    if not left or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    return dot / (left_norm * right_norm) if left_norm and right_norm else 0.0


async def replace_resume_index(candidate_id: str, chunks: list[ResumeChunk]) -> None:
    embeddings = await _safe_embeddings([chunk.content for chunk in chunks])
    with connect() as db:
        existing = db.execute(
            "SELECT id FROM resume_chunks WHERE candidate_id = ?", (candidate_id,)
        ).fetchall()
        for row in existing:
            db.execute("DELETE FROM resume_chunks_fts WHERE chunk_id = ?", (row["id"],))
        db.execute("DELETE FROM resume_chunks WHERE candidate_id = ?", (candidate_id,))

        for index, chunk in enumerate(chunks):
            chunk_id = str(uuid.uuid4())
            embedding = embeddings[index] if embeddings else None
            db.execute(
                """
                INSERT INTO resume_chunks(
                    id, candidate_id, source, title, position, content, embedding_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    chunk_id,
                    candidate_id,
                    chunk.source,
                    chunk.title,
                    chunk.position,
                    chunk.content,
                    json.dumps(embedding) if embedding else None,
                ),
            )
            db.execute(
                """
                INSERT INTO resume_chunks_fts(chunk_id, candidate_id, title, content)
                VALUES (?, ?, ?, ?)
                """,
                (chunk_id, candidate_id, chunk.title, chunk.content),
            )


async def add_document(candidate_id: str, title: str, content: str) -> int:
    paragraphs = [line.strip() for line in content.splitlines() if line.strip()]
    chunks = [
        ResumeChunk(title, "\n".join(paragraphs[index : index + 5]), index, "supporting")
        for index in range(0, len(paragraphs), 5)
    ] or [ResumeChunk(title, content, 0, "supporting")]
    embeddings = await _safe_embeddings([chunk.content for chunk in chunks])
    with connect() as db:
        start = db.execute(
            """
            SELECT COALESCE(MAX(position), -1) + 1 AS value
            FROM resume_chunks WHERE candidate_id = ?
            """,
            (candidate_id,),
        ).fetchone()["value"]
        for index, chunk in enumerate(chunks):
            chunk_id = str(uuid.uuid4())
            embedding = embeddings[index] if embeddings else None
            position = start + index
            db.execute(
                """
                INSERT INTO resume_chunks(
                    id, candidate_id, source, title, position, content, embedding_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    chunk_id,
                    candidate_id,
                    chunk.source,
                    title,
                    position,
                    chunk.content,
                    json.dumps(embedding) if embedding else None,
                ),
            )
            db.execute(
                "INSERT INTO resume_chunks_fts VALUES (?, ?, ?, ?)",
                (chunk_id, candidate_id, title, chunk.content),
            )
    return len(chunks)


async def search(candidate_id: str, query: str, limit: int = 5) -> list[dict[str, Any]]:
    """只检索当前候选人的单一知识库，避免简历之间串库。"""

    tokens = _tokens(query)
    lexical: list[dict[str, Any]] = []
    with connect() as db:
        if tokens:
            match_query = " OR ".join(f'"{token}"' for token in tokens)
            try:
                rows = db.execute(
                    """
                    SELECT c.id, c.title, c.content, c.source, c.position,
                           bm25(resume_chunks_fts) AS rank,
                           c.embedding_json
                    FROM resume_chunks_fts f
                    JOIN resume_chunks c ON c.id = f.chunk_id
                    WHERE f.resume_chunks_fts MATCH ? AND c.candidate_id = ?
                    ORDER BY rank
                    LIMIT ?
                    """,
                    (match_query, candidate_id, limit * 3),
                ).fetchall()
                lexical = [dict(row) for row in rows]
            except sqlite3.OperationalError:
                logger.exception("FTS5 query failed; using ordered candidate chunks")
                lexical = []

        if not lexical:
            rows = db.execute(
                """
                SELECT id, title, content, source, position, embedding_json
                FROM resume_chunks WHERE candidate_id = ?
                ORDER BY position LIMIT ?
                """,
                (candidate_id, limit * 3),
            ).fetchall()
            lexical = [dict(row) for row in rows]

    query_embedding = await _safe_embeddings([query])
    for position, item in enumerate(lexical):
        lexical_score = max(0.0, 1.0 - position / max(1, len(lexical)))
        vector = decode_json(item.pop("embedding_json", None), [])
        semantic_score = _cosine(query_embedding[0], vector) if query_embedding else 0.0
        item["score"] = round(0.65 * lexical_score + 0.35 * semantic_score, 4)

    lexical.sort(key=lambda item: item["score"], reverse=True)
    return lexical[:limit]


def list_chunks(candidate_id: str) -> list[dict[str, Any]]:
    with connect() as db:
        rows = db.execute(
            """
            SELECT id, source, title, position, content
            FROM resume_chunks WHERE candidate_id = ? ORDER BY position
            """,
            (candidate_id,),
        ).fetchall()
    return [dict(row) for row in rows]
