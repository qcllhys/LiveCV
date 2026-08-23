"""对话式简历工作台：收集事实、生成草稿并一键创建候选人 Agent。"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from .candidate_agent import create_candidate, get_candidate, now_iso
from .database import connect, decode_json
from .llm import model_gateway
from .responsibility import responsibility
from .resume_parser import clean_text

STAGES = [
    (
        "basics",
        "先认识一下你：请告诉我姓名、目标岗位、所在城市，以及希望展示的联系方式。",
    ),
    (
        "experience",
        "请按时间说说工作或实习经历：公司/团队、岗位、时间、主要职责和结果。没有可写“暂无”。",
    ),
    (
        "projects",
        "挑 1～3 个最能证明能力的项目，分别说明背景、你的行动、技术取舍和量化结果。",
    ),
    (
        "education",
        "请补充教育经历：学校、专业、学历、起止时间，以及值得写入的课程或荣誉。",
    ),
    (
        "skills",
        "请列出真正掌握的技能，并尽量说明熟练程度或使用场景。",
    ),
    (
        "highlights",
        "最后还有证书、奖项、开源作品、个人优势或其他亮点吗？没有可写“暂无”。",
    ),
]

SECTION_TITLES = {
    "experience": "工作 / 实习经历",
    "projects": "项目经历",
    "education": "教育经历",
    "skills": "专业技能",
    "highlights": "证书、荣誉与其他亮点",
}


def _row_to_draft(row: Any) -> dict[str, Any]:
    result = dict(row)
    result["profile"] = decode_json(result.pop("profile_json"), {})
    result["messages"] = _messages(result["id"])
    stage_keys = {item[0] for item in STAGES}
    answered = len(stage_keys & set(result["profile"].get("answers", {})))
    result["progress"] = {"answered": answered, "total": len(STAGES)}
    result["ready_to_finalize"] = answered >= 3 or bool(
        result["profile"].get("source_resume", "").strip()
    )
    return result


def _messages(draft_id: str) -> list[dict[str, Any]]:
    with connect() as db:
        rows = db.execute(
            """
            SELECT id, role, content, created_at FROM resume_draft_messages
            WHERE draft_id = ? ORDER BY created_at, rowid
            """,
            (draft_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def _save_message(draft_id: str, role: str, content: str) -> None:
    with connect() as db:
        db.execute(
            """
            INSERT INTO resume_draft_messages(id, draft_id, role, content, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (str(uuid.uuid4()), draft_id, role, content.strip(), now_iso()),
        )


def get_draft(draft_id: str) -> dict[str, Any]:
    with connect() as db:
        row = db.execute("SELECT * FROM resume_drafts WHERE id = ?", (draft_id,)).fetchone()
    if not row:
        raise KeyError("简历草稿不存在。")
    return _row_to_draft(row)


def list_drafts(principal_id: str | None = None) -> list[dict[str, Any]]:
    query = "SELECT * FROM resume_drafts"
    params: tuple[str, ...] = ()
    if principal_id:
        query += " WHERE principal_id = ?"
        params = (principal_id,)
    query += " ORDER BY updated_at DESC"
    with connect() as db:
        rows = db.execute(query, params).fetchall()
    return [_row_to_draft(row) for row in rows]


def _extract_basics(text: str, profile: dict[str, Any]) -> None:
    name_match = re.search(
        r"(?:我叫|姓名(?:是|为|[:：])?)\s*([\u4e00-\u9fff]{2,5}|[A-Za-z][A-Za-z .'-]{1,30})",
        text,
    )
    if name_match:
        profile["name"] = name_match.group(1).strip("，,。. ")
    role_match = re.search(
        r"(?:目标岗位|应聘|想做|岗位)(?:是|为|[:：])?\s*([^，。；;\n]{2,30})",
        text,
    )
    if role_match:
        profile["target_role"] = role_match.group(1).strip()
    email = re.search(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", text)
    phone = re.search(r"(?<!\d)1[3-9]\d{9}(?!\d)", text)
    if email:
        profile["email"] = email.group(0)
    if phone:
        profile["phone"] = phone.group(0)


def _build_markdown(profile: dict[str, Any], target_role: str = "") -> str:
    answers = profile.get("answers", {})
    name = profile.get("name") or "候选人"
    role = profile.get("target_role") or target_role or "目标岗位待确认"
    contacts = [value for value in (profile.get("phone"), profile.get("email")) if value]
    lines = [f"# {name}", "", f"**求职目标：{role}**"]
    if contacts:
        lines.extend(["", " ｜ ".join(contacts)])
    basics = answers.get("basics", "")
    if basics:
        lines.extend(["", "## 个人概况", "", basics])
    if answers.get("existing_resume"):
        lines.extend(["", "## 原简历材料", "", answers["existing_resume"]])
    for key in ("experience", "projects", "education", "skills", "highlights"):
        value = answers.get(key, "")
        if value and value.strip() not in {"暂无", "无", "没有"}:
            lines.extend(["", f"## {SECTION_TITLES[key]}", "", value])
    if answers.get("additional"):
        lines.extend(["", "## 补充信息", "", answers["additional"]])
    if len(lines) <= 3:
        lines.extend(["", "## 个人概况", "", "信息待补充。"])
    return "\n".join(lines).strip()


def create_draft(
    *,
    principal_id: str,
    name: str = "",
    target_role: str = "",
    seed_text: str = "",
) -> dict[str, Any]:
    draft_id = str(uuid.uuid4())
    profile: dict[str, Any] = {
        "name": name.strip(),
        "target_role": target_role.strip(),
        "answers": {},
        "stage_index": 0,
    }
    seed = clean_text(seed_text)
    if seed:
        profile["answers"]["existing_resume"] = seed
        profile["source_resume"] = seed
    timestamp = now_iso()
    with connect() as db:
        db.execute(
            """
            INSERT INTO resume_drafts(
                id, principal_id, name, target_role, status, profile_json,
                resume_markdown, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'collecting', ?, ?, ?, ?)
            """,
            (
                draft_id,
                principal_id,
                name.strip(),
                target_role.strip(),
                json.dumps(profile, ensure_ascii=False),
                seed,
                timestamp,
                timestamp,
            ),
        )
    responsibility.bind_agent(
        entity_type="resume_draft",
        entity_id=draft_id,
        role="resume_writer",
        name=f"简历撰写 Agent · {name.strip() or draft_id[:8]}",
        capabilities=["resume:write", "resume:finalize"],
        resources=[f"draft://{draft_id}/*"],
        purpose="与用户对话收集真实经历，在不虚构事实的前提下生成简历",
        principal_id=principal_id,
    )
    welcome = (
        "我会通过 6 组问题和你一起完成简历，只整理你明确提供的事实，不会虚构经历。"
        + ("我已收到旧简历，可以边聊边补充和重写。" if seed else "")
        + f"\n\n{STAGES[0][1]}"
    )
    _save_message(draft_id, "assistant", welcome)
    return get_draft(draft_id)


def _local_reply(profile: dict[str, Any], answered_key: str) -> str:
    next_index = int(profile.get("stage_index", 0))
    title = SECTION_TITLES.get(
        answered_key,
        "补充信息" if answered_key == "additional" else "基本信息",
    )
    if next_index >= len(STAGES):
        return (
            f"已记录“{title}”。六组信息已经收齐，你可以继续补充或直接点击“生成候选人 Agent”。"
        )
    return f"已记录“{title}”，我会把原始事实保留在草稿中。\n\n{STAGES[next_index][1]}"


async def add_draft_message(draft_id: str, content: str) -> dict[str, Any]:
    draft = get_draft(draft_id)
    if draft["status"] == "finalized":
        raise ValueError("草稿已经生成候选人，如需修改请新建草稿。")
    body = {"content": content}
    decision = responsibility.authorize(
        entity_type="resume_draft",
        entity_id=draft_id,
        role="resume_writer",
        action="resume:write",
        resource=f"draft://{draft_id}/messages",
        body=body,
    )
    _save_message(draft_id, "user", content)
    profile = draft["profile"]
    stage_index = int(profile.get("stage_index", 0))
    if stage_index >= len(STAGES):
        stage_key = "additional"
        previous = profile.setdefault("answers", {}).get(stage_key, "")
        profile["answers"][stage_key] = f"{previous}\n{content.strip()}".strip()
    else:
        stage_key = STAGES[stage_index][0]
        profile.setdefault("answers", {})[stage_key] = content.strip()
    if stage_key == "basics":
        _extract_basics(content, profile)
    profile["stage_index"] = min(stage_index + 1, len(STAGES))
    local_reply = _local_reply(profile, stage_key)
    reply = local_reply
    if model_gateway.enabled:
        history = draft["messages"][-10:] + [{"role": "user", "content": content}]
        try:
            generated = await model_gateway.chat(
                [
                    {
                        "role": "system",
                        "content": (
                            "你是严谨的中文简历顾问。只根据用户已经说出的事实回应，禁止虚构公司、项目、"
                            "指标或技能。先用一句话指出刚才信息中最值得写进简历的事实或仍缺的量化信息，"
                            f"然后自然地提出下一问：{local_reply} 回答控制在180字内。"
                        ),
                    },
                    *[{"role": item["role"], "content": item["content"]} for item in history],
                ],
                temperature=0.2,
            )
            if generated:
                reply = generated
        except Exception:
            # 在线模型短暂不可用时，采集流程仍可继续。
            reply = local_reply
    markdown = _build_markdown(profile, draft["target_role"])
    with connect() as db:
        db.execute(
            """
            UPDATE resume_drafts
            SET name = ?, target_role = ?, profile_json = ?, resume_markdown = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                profile.get("name") or draft["name"],
                profile.get("target_role") or draft["target_role"],
                json.dumps(profile, ensure_ascii=False),
                markdown,
                now_iso(),
                draft_id,
            ),
        )
    _save_message(draft_id, "assistant", reply)
    responsibility.record(
        decision,
        outcome="completed",
        output={"stage": stage_key, "reply": reply, "draft_hash_input": markdown},
    )
    return get_draft(draft_id)


def _strip_markdown_fence(value: str) -> str:
    text = value.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:markdown|md)?\s*", "", text, flags=re.I)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


async def finalize_draft(draft_id: str) -> dict[str, Any]:
    draft = get_draft(draft_id)
    if draft["candidate_id"]:
        return {"draft": draft, "candidate": get_candidate(draft["candidate_id"])}
    decision = responsibility.authorize(
        entity_type="resume_draft",
        entity_id=draft_id,
        role="resume_writer",
        action="resume:finalize",
        resource=f"draft://{draft_id}/final",
        body={"profile": draft["profile"]},
    )
    markdown = draft["resume_markdown"] or _build_markdown(
        draft["profile"], draft["target_role"]
    )
    if model_gateway.enabled:
        try:
            generated = await model_gateway.chat(
                [
                    {
                        "role": "system",
                        "content": (
                            "把用户事实整理成一份专业中文 Markdown 简历。禁止添加用户没有"
                            "提供的经历、数字、技能或评价；缺失项直接省略。使用清晰标题和"
                            "要点，只输出 Markdown。"
                        ),
                    },
                    {
                        "role": "user",
                        "content": json.dumps(draft["profile"], ensure_ascii=False),
                    },
                ],
                temperature=0.15,
            )
            if generated:
                markdown = _strip_markdown_fence(generated)
        except Exception:
            pass
    if len(clean_text(markdown)) < 20:
        raise ValueError("信息还不足以生成简历，请至少完成基本信息、经历和技能。")
    candidate = await create_candidate(
        markdown,
        name=draft["profile"].get("name") or draft["name"],
        target_role=draft["profile"].get("target_role") or draft["target_role"],
        principal_id=draft["principal_id"],
    )
    with connect() as db:
        db.execute(
            """
            UPDATE resume_drafts
            SET status = 'finalized', resume_markdown = ?, candidate_id = ?, updated_at = ?
            WHERE id = ?
            """,
            (markdown, candidate["id"], now_iso(), draft_id),
        )
    responsibility.record(
        decision,
        outcome="completed",
        output={"candidate_id": candidate["id"], "resume": markdown},
    )
    return {"draft": get_draft(draft_id), "candidate": candidate}
