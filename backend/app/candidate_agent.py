"""候选人管理与“简历本人”回答逻辑。"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from typing import Any

from .database import connect, decode_json
from .llm import model_gateway
from .resume_parser import build_profile, clean_text, split_resume
from .resume_rag import replace_resume_index, search

logger = logging.getLogger(__name__)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _candidate_dict(row: Any) -> dict[str, Any]:
    candidate = dict(row)
    candidate["profile"] = decode_json(candidate.pop("profile_json", "{}"), {})
    return candidate


async def create_candidate(
    resume_text: str,
    name: str = "",
    target_role: str = "",
    jd_text: str = "",
    principal_id: str | None = None,
) -> dict[str, Any]:
    text = clean_text(resume_text)
    if len(text) < 20:
        raise ValueError("简历内容太短，至少需要 20 个字符。")

    candidate_id = str(uuid.uuid4())
    profile = build_profile(text, name, target_role)
    timestamp = now_iso()
    with connect() as db:
        db.execute(
            """
            INSERT INTO candidates(
                id, name, target_role, resume_text, jd_text, profile_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                candidate_id,
                profile["name"],
                target_role,
                text,
                jd_text.strip(),
                json.dumps(profile, ensure_ascii=False),
                timestamp,
                timestamp,
            ),
        )
    await replace_resume_index(candidate_id, split_resume(text))
    # 延迟导入避免责任层初始化时与候选人模块形成循环依赖。
    from .responsibility import responsibility

    responsibility.bind_agent(
        entity_type="candidate",
        entity_id=candidate_id,
        role="candidate",
        name=f"候选人 Agent · {profile['name']}",
        capabilities=["candidate:answer", "knowledge:read"],
        resources=[f"candidate://{candidate_id}/*"],
        purpose="仅依据该候选人的简历和补充材料回答面试官问题",
        principal_id=principal_id,
    )
    responsibility.bind_agent(
        entity_type="candidate",
        entity_id=candidate_id,
        role="career_coach",
        name=f"职业分析 Agent · {profile['name']}",
        capabilities=[
            "career:analyze",
            "career:diagnose",
            "career:match",
            "career:radar",
            "career:overview",
        ],
        resources=[f"candidate://{candidate_id}/*"],
        purpose="分析简历质量、岗位匹配、能力差距和面试表现",
        principal_id=principal_id,
    )
    return get_candidate(candidate_id)


def list_candidates() -> list[dict[str, Any]]:
    with connect() as db:
        rows = db.execute(
            """
            SELECT c.*, COUNT(k.id) AS chunk_count
            FROM candidates c
            LEFT JOIN resume_chunks k ON k.candidate_id = c.id
            GROUP BY c.id ORDER BY c.updated_at DESC
            """
        ).fetchall()
    return [_candidate_dict(row) for row in rows]


def get_candidate(candidate_id: str) -> dict[str, Any]:
    with connect() as db:
        row = db.execute(
            """
            SELECT c.*, COUNT(k.id) AS chunk_count
            FROM candidates c
            LEFT JOIN resume_chunks k ON k.candidate_id = c.id
            WHERE c.id = ? GROUP BY c.id
            """,
            (candidate_id,),
        ).fetchone()
    if row is None:
        raise KeyError("候选人不存在。")
    return _candidate_dict(row)


def update_candidate(
    candidate_id: str,
    name: str | None = None,
    target_role: str | None = None,
    jd_text: str | None = None,
) -> dict[str, Any]:
    current = get_candidate(candidate_id)
    values = {
        "name": current["name"] if name is None else name.strip() or current["name"],
        "target_role": current["target_role"] if target_role is None else target_role.strip(),
        "jd_text": current["jd_text"] if jd_text is None else jd_text.strip(),
    }
    profile = current["profile"]
    profile["name"] = values["name"]
    profile["target_role"] = values["target_role"]
    with connect() as db:
        db.execute(
            """
            UPDATE candidates
            SET name = ?, target_role = ?, jd_text = ?, profile_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                values["name"],
                values["target_role"],
                values["jd_text"],
                json.dumps(profile, ensure_ascii=False),
                now_iso(),
                candidate_id,
            ),
        )
    return get_candidate(candidate_id)


def delete_candidate(candidate_id: str) -> None:
    get_candidate(candidate_id)
    from .responsibility import responsibility

    with connect() as db:
        interview_ids = [
            row["id"]
            for row in db.execute(
                "SELECT id FROM interview_sessions WHERE candidate_id = ?",
                (candidate_id,),
            ).fetchall()
        ]
    for interview_id in interview_ids:
        responsibility.retire_entity("interview", interview_id)
    responsibility.retire_entity("candidate", candidate_id)
    with connect() as db:
        chunk_ids = db.execute(
            "SELECT id FROM resume_chunks WHERE candidate_id = ?", (candidate_id,)
        ).fetchall()
        for row in chunk_ids:
            db.execute("DELETE FROM resume_chunks_fts WHERE chunk_id = ?", (row["id"],))
        db.execute("DELETE FROM candidates WHERE id = ?", (candidate_id,))


def _conversation(candidate_id: str, conversation_id: str | None, title: str) -> str:
    if conversation_id:
        with connect() as db:
            exists = db.execute(
                "SELECT id FROM conversations WHERE id = ? AND candidate_id = ?",
                (conversation_id, candidate_id),
            ).fetchone()
        if exists:
            return conversation_id

    new_id = str(uuid.uuid4())
    timestamp = now_iso()
    with connect() as db:
        db.execute(
            """
            INSERT INTO conversations(id, candidate_id, title, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (new_id, candidate_id, title[:48], timestamp, timestamp),
        )
    return new_id


def _save_message(
    conversation_id: str,
    role: str,
    content: str,
    evidence: list[dict[str, Any]] | None = None,
    trace: list[str] | None = None,
) -> None:
    with connect() as db:
        db.execute(
            """
            INSERT INTO messages(
                id, conversation_id, role, content, evidence_json, trace_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(uuid.uuid4()),
                conversation_id,
                role,
                content,
                json.dumps(evidence or [], ensure_ascii=False),
                json.dumps(trace or [], ensure_ascii=False),
                now_iso(),
            ),
        )
        db.execute(
            "UPDATE conversations SET updated_at = ? WHERE id = ?",
            (now_iso(), conversation_id),
        )


def _history(conversation_id: str, limit: int = 8) -> list[dict[str, str]]:
    with connect() as db:
        rows = db.execute(
            """
            SELECT role, content FROM messages WHERE conversation_id = ?
            ORDER BY created_at DESC LIMIT ?
            """,
            (conversation_id, limit),
        ).fetchall()
    return [dict(row) for row in reversed(rows)]


def conversation_detail(conversation_id: str) -> dict[str, Any]:
    with connect() as db:
        conversation = db.execute(
            "SELECT * FROM conversations WHERE id = ?", (conversation_id,)
        ).fetchone()
        if conversation is None:
            raise KeyError("会话不存在。")
        messages = db.execute(
            "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at",
            (conversation_id,),
        ).fetchall()
    result = dict(conversation)
    result["messages"] = []
    for row in messages:
        item = dict(row)
        item["evidence"] = decode_json(item.pop("evidence_json"), [])
        item["trace"] = decode_json(item.pop("trace_json"), [])
        result["messages"].append(item)
    return result


def _fallback_answer(candidate: dict[str, Any], question: str, evidence: list[dict]) -> str:
    name = candidate["name"]
    if not evidence:
        return (
            f"我是{name}。这项信息在我的简历和补充材料中没有明确记录，"
            "我不想编造经历。您可以继续追问已有项目、技能或教育经历。"
        )
    excerpts = []
    for item in evidence[:2]:
        content = item["content"].replace("\n", " ")
        excerpts.append(f"关于{item['title']}，简历中记录的是：{content[:220]}")
    return (
        f"我是{name}。针对“{question}”，我能依据简历确认的是："
        + "；".join(excerpts)
        + "。以上回答只基于已导入材料，未补写简历中不存在的事实。"
    )


def _prompt(
    candidate: dict[str, Any],
    question: str,
    evidence: list[dict[str, Any]],
    history: list[dict[str, str]],
) -> list[dict[str, str]]:
    context = "\n\n".join(
        f"[证据 {index + 1}｜{item['title']}]\n{item['content']}"
        for index, item in enumerate(evidence)
    )
    system = f"""
你正在扮演候选人“{candidate["name"]}”，目标岗位是“{candidate["target_role"] or "未指定"}”。
面试官会根据简历进行深入追问。请用第一人称、自然口语、简洁但有细节地回答。
只能使用下方简历证据和对话里已经出现的事实；没有证据时必须明确说简历未记录，禁止编造。
被追问技术取舍时，可解释证据中已有技术的合理常识，但不得虚构项目数据和个人贡献。

当前检索证据：
{context or "未检索到相关证据"}
""".strip()
    messages = [{"role": "system", "content": system}]
    messages.extend(history[-6:])
    messages.append({"role": "user", "content": question})
    return messages


async def stream_candidate_answer(
    candidate_id: str,
    question: str,
    conversation_id: str | None = None,
) -> AsyncIterator[dict[str, Any]]:
    from .responsibility import responsibility

    candidate = get_candidate(candidate_id)
    if not responsibility.binding("candidate", candidate_id, "candidate"):
        responsibility.bind_agent(
            entity_type="candidate",
            entity_id=candidate_id,
            role="candidate",
            name=f"候选人 Agent · {candidate['name']}",
            capabilities=["candidate:answer", "knowledge:read"],
            resources=[f"candidate://{candidate_id}/*"],
            purpose="仅依据该候选人的简历和补充材料回答面试官问题",
        )
    action_body = {"question": question, "conversation_id": conversation_id}
    decision = responsibility.authorize(
        entity_type="candidate",
        entity_id=candidate_id,
        role="candidate",
        action="candidate:answer",
        resource=f"candidate://{candidate_id}/chat",
        body=action_body,
        metadata={"candidate_id": candidate_id},
    )
    conversation_id = _conversation(candidate_id, conversation_id, question)
    previous = _history(conversation_id)
    _save_message(conversation_id, "user", question)

    yield {"type": "session", "conversation_id": conversation_id}
    trace = [
        "锁定当前候选人的独立简历知识库",
        "从问题中提取关键词并执行 FTS5 检索",
        "对检索片段重排，生成仅基于证据的候选人回答",
    ]
    yield {"type": "trace", "steps": trace}

    evidence = await search(candidate_id, question, limit=4)
    safe_evidence = [
        {
            "id": item["id"],
            "title": item["title"],
            "source": item["source"],
            "content": item["content"],
            "score": item["score"],
        }
        for item in evidence
    ]
    yield {"type": "evidence", "items": safe_evidence}

    answer = ""
    outcome = "failed"
    try:
        if model_gateway.enabled:
            try:
                async for delta in model_gateway.stream_chat(
                    _prompt(candidate, question, evidence, previous)
                ):
                    answer += delta
                    yield {"type": "delta", "text": delta}
            except Exception:
                logger.exception(
                    "Remote candidate answer failed; using local fallback",
                    extra={"candidate_id": candidate_id, "conversation_id": conversation_id},
                )
                yield {
                    "type": "warning",
                    "message": "在线模型暂时不可用，已切换为本地证据回答。",
                }

        if not answer:
            answer = _fallback_answer(candidate, question, evidence)
            # 本地回退也分段发送，前端可复用同一套流式渲染。
            for index in range(0, len(answer), 18):
                yield {"type": "delta", "text": answer[index : index + 18]}

        _save_message(conversation_id, "assistant", answer, safe_evidence, trace)
        outcome = "completed"
        yield {
            "type": "done",
            "answer": answer,
            "authorization_id": decision.authorization_id,
            "agent_id": decision.agent_id,
            "work_order_id": decision.work_order_id,
        }
    finally:
        responsibility.record(
            decision,
            outcome=outcome,
            output={"answer": answer, "evidence_ids": [item["id"] for item in safe_evidence]},
        )
