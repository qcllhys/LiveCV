"""自适应模拟面试：简历深挖、JD 定向、逐题诊断与责任追溯。"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from .candidate_agent import get_candidate, now_iso
from .career_tools import match_jd
from .database import connect, decode_json
from .diagnosis import diagnose, save_diagnosis
from .responsibility import responsibility

DEFAULT_QUESTIONS = [
    "请用两分钟介绍你自己，并说明为什么适合目标岗位。",
    "选择简历中最有挑战的项目，说明背景、你的职责和最终结果。",
    "这个项目为什么选择当前技术方案？你比较过哪些替代方案？",
    "讲一次出现严重问题或方案失败的经历，你是如何定位和解决的？",
    "如果重新做一次，你会改变什么？为什么？",
    "你如何验证自己的工作确实产生了业务或工程价值？",
    "你目前最大的能力短板是什么，最近如何改进？",
]

STOP_WORDS = {
    "负责",
    "相关",
    "工作",
    "岗位",
    "要求",
    "能力",
    "经验",
    "熟悉",
    "掌握",
    "以上",
    "优先",
    "以及",
    "进行",
}


def _keywords(text: str, limit: int = 8) -> list[str]:
    english = re.findall(r"[A-Za-z][A-Za-z0-9+.#_-]{1,30}", text)
    chinese = re.findall(r"[\u4e00-\u9fff]{2,8}", text)
    values = []
    for value in english + chinese:
        clean = value.strip().lower() if value.isascii() else value.strip()
        if clean not in STOP_WORDS and clean not in values:
            values.append(clean)
    return values[:limit]


def generate_questions(
    candidate: dict[str, Any],
    count: int,
    *,
    interview_type: str = "resume",
    jd_text: str = "",
    difficulty: str = "medium",
) -> tuple[list[str], list[dict[str, str]]]:
    """生成覆盖面明确的题目计划，远程模型不可用时仍可完整运行。"""

    profile = candidate["profile"]
    skills = profile.get("skills", [])
    role = candidate["target_role"] or "目标岗位"
    jd_keywords = _keywords(jd_text)
    questions: list[tuple[str, str, str]] = [
        (f"请用两分钟介绍自己，并说明你与“{role}”最匹配的三点。", "综合匹配", "medium")
    ]
    if interview_type == "job" and jd_text.strip():
        if jd_keywords:
            questions.append(
                (
                    f"JD 重点提到 {jd_keywords[0]}。请用简历中的真实案例证明你的掌握程度。",
                    "JD 核心技能",
                    difficulty,
                )
            )
        if len(jd_keywords) > 1:
            questions.append(
                (
                    f"围绕 {jd_keywords[1]}，这个岗位可能遇到什么实际挑战？你会如何推进？",
                    "岗位场景",
                    difficulty,
                )
            )
        questions.append(
            (
                "对照这份 JD，你认为自己最明显的能力缺口是什么？给出具体补强计划。",
                "差距认知",
                "hard",
            )
        )
    if skills:
        questions.append(
            (
                f"简历提到 {skills[0]}，请讲一个你真正用它解决问题的案例，并说明技术取舍。",
                "技术深度",
                difficulty,
            )
        )
    questions.extend(
        [
            (DEFAULT_QUESTIONS[1], "项目经验", "medium"),
            (DEFAULT_QUESTIONS[2], "系统设计", "hard"),
            (DEFAULT_QUESTIONS[3], "问题解决", "medium"),
            (DEFAULT_QUESTIONS[5], "结果与价值", "medium"),
            (DEFAULT_QUESTIONS[6], "成长潜力", "easy"),
            (DEFAULT_QUESTIONS[4], "复盘能力", "medium"),
            (
                "当需求、时间和质量发生冲突时，你如何排序并与相关方达成一致？",
                "沟通协作",
                "medium",
            ),
            (
                "请描述一次你主动发现风险、设计验证方案并避免问题扩大的经历。",
                "风险意识",
                "hard",
            ),
            (
                "如果业务量增长十倍，你会优先检查和改造系统的哪些部分？",
                "系统设计",
                "hard",
            ),
            (
                "请举例说明你如何把一个模糊目标拆成可验收、可复盘的任务。",
                "执行力",
                "medium",
            ),
            (
                "你如何保证交付质量？请说明测试、监控和上线后的验证方式。",
                "工程质量",
                "medium",
            ),
        ]
    )
    selected: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    for item in questions:
        if item[0] not in seen:
            selected.append(item)
            seen.add(item[0])
        if len(selected) >= count:
            break
    return (
        [item[0] for item in selected],
        [
            {"question": item[0], "dimension": item[1], "difficulty": item[2]}
            for item in selected
        ],
    )


def start_interview(
    candidate_id: str,
    mode: str,
    question_count: int,
    *,
    interview_type: str = "resume",
    jd_text: str = "",
    difficulty: str = "medium",
    principal_id: str | None = None,
) -> dict[str, Any]:
    candidate = get_candidate(candidate_id)
    effective_jd = jd_text.strip() or candidate.get("jd_text", "").strip()
    if interview_type == "job" and len(effective_jd) < 10:
        raise ValueError("岗位定向面试需要至少 10 个字符的 JD。")
    questions, focus = generate_questions(
        candidate,
        question_count,
        interview_type=interview_type,
        jd_text=effective_jd,
        difficulty=difficulty,
    )
    session_id = str(uuid.uuid4())
    timestamp = now_iso()
    with connect() as db:
        db.execute(
            """
            INSERT INTO interview_sessions(
                id, candidate_id, mode, status, current_index,
                questions_json, answers_json, diagnoses_json, created_at, updated_at,
                interview_type, jd_text, difficulty, focus_json
            ) VALUES (?, ?, ?, 'running', 0, ?, '[]', '[]', ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                candidate_id,
                mode,
                json.dumps(questions, ensure_ascii=False),
                timestamp,
                timestamp,
                interview_type,
                effective_jd,
                difficulty,
                json.dumps(focus, ensure_ascii=False),
            ),
        )
    owner = principal_id or responsibility.principal_id or None
    responsibility.bind_agent(
        entity_type="interview",
        entity_id=session_id,
        role="interviewer",
        name=f"AI 面试官 · {candidate['name']}",
        capabilities=["interview:question", "knowledge:read"],
        resources=[f"interview://{session_id}/*", f"candidate://{candidate_id}/*"],
        purpose="依据候选人简历和指定 JD 进行边界清晰的模拟面试",
        principal_id=owner,
    )
    responsibility.bind_agent(
        entity_type="interview",
        entity_id=session_id,
        role="evaluator",
        name=f"回答评估 Agent · {candidate['name']}",
        capabilities=["interview:evaluate", "interview:report"],
        resources=[f"interview://{session_id}/*"],
        purpose="对模拟面试回答进行结构化诊断并生成报告",
        principal_id=owner,
    )
    decision = responsibility.authorize(
        entity_type="interview",
        entity_id=session_id,
        role="interviewer",
        action="interview:question",
        resource=f"interview://{session_id}/questions/0",
        body={"question": questions[0], "type": interview_type},
    )
    responsibility.record(
        decision,
        outcome="completed",
        output={"question": questions[0], "focus": focus[0] if focus else {}},
    )
    return get_interview(session_id)


def get_interview(session_id: str) -> dict[str, Any]:
    with connect() as db:
        row = db.execute(
            "SELECT * FROM interview_sessions WHERE id = ?", (session_id,)
        ).fetchone()
    if row is None:
        raise KeyError("面试会话不存在。")
    result = dict(row)
    result["questions"] = decode_json(result.pop("questions_json"), [])
    result["answers"] = decode_json(result.pop("answers_json"), [])
    result["diagnoses"] = decode_json(result.pop("diagnoses_json"), [])
    result["focus"] = decode_json(result.pop("focus_json", "[]"), [])
    index = result["current_index"]
    result["current_question"] = (
        result["questions"][index] if index < len(result["questions"]) else None
    )
    result["current_focus"] = result["focus"][index] if index < len(result["focus"]) else None
    result["progress"] = {
        "answered": len(result["answers"]),
        "total": len(result["questions"]),
    }
    result["agents"] = responsibility.entity_agents("interview", session_id)
    return result


def _adaptive_follow_up(question: str, result: dict[str, Any]) -> str:
    gap = result.get("gaps", ["缺少关键证据"])[0]
    if result["score"] < 45:
        return f"针对刚才的回答，{gap}。请重新用“背景—个人行动—量化结果”完整回答：{question}"
    return f"追问刚才的回答：{gap}。请补充一个具体细节，并说明你的判断依据。"


def answer_interview(session_id: str, answer: str) -> dict[str, Any]:
    session = get_interview(session_id)
    if session["status"] != "running" or not session["current_question"]:
        raise ValueError("面试已经结束，不能继续提交回答。")

    question = session["current_question"]
    evaluation = responsibility.authorize(
        entity_type="interview",
        entity_id=session_id,
        role="evaluator",
        action="interview:evaluate",
        resource=f"interview://{session_id}/answers/{session['current_index']}",
        body={"question": question, "answer": answer},
    )
    result = diagnose(question, answer)
    diagnosis_id = save_diagnosis(
        question, answer, result, session["candidate_id"], session_id
    )
    result["id"] = diagnosis_id
    answers = session["answers"] + [{"question": question, "answer": answer}]
    diagnoses = session["diagnoses"] + [result]
    next_index = session["current_index"] + 1
    questions = list(session["questions"])
    focus = list(session["focus"])
    if next_index < len(questions) and result["score"] < 65:
        planned = questions[next_index]
        questions[next_index] = _adaptive_follow_up(question, result)
        if next_index < len(focus):
            focus[next_index] = {
                **focus[next_index],
                "adaptive": "true",
                "original_question": planned,
            }
    status = "completed" if next_index >= len(questions) else "running"
    with connect() as db:
        db.execute(
            """
            UPDATE interview_sessions
            SET answers_json = ?, diagnoses_json = ?, questions_json = ?, focus_json = ?,
                current_index = ?, status = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                json.dumps(answers, ensure_ascii=False),
                json.dumps(diagnoses, ensure_ascii=False),
                json.dumps(questions, ensure_ascii=False),
                json.dumps(focus, ensure_ascii=False),
                next_index,
                status,
                now_iso(),
                session_id,
            ),
        )
    responsibility.record(
        evaluation,
        outcome="completed",
        output={"diagnosis_id": diagnosis_id, "score": result["score"]},
    )
    if status == "running":
        next_decision = responsibility.authorize(
            entity_type="interview",
            entity_id=session_id,
            role="interviewer",
            action="interview:question",
            resource=f"interview://{session_id}/questions/{next_index}",
            body={"question": questions[next_index], "adaptive": result["score"] < 65},
        )
        responsibility.record(
            next_decision,
            outcome="completed",
            output={"question": questions[next_index]},
        )
    updated = get_interview(session_id)
    updated["latest_diagnosis"] = result
    return updated


def interview_report(session_id: str) -> dict[str, Any]:
    session = get_interview(session_id)
    decision = responsibility.authorize(
        entity_type="interview",
        entity_id=session_id,
        role="evaluator",
        action="interview:report",
        resource=f"interview://{session_id}/report",
        body={"answered": len(session["answers"])},
    )
    diagnoses = session["diagnoses"]
    average = round(sum(item["score"] for item in diagnoses) / max(1, len(diagnoses)))
    gap_counts: dict[str, int] = {}
    dimension_scores: dict[str, list[int]] = {}
    for item in diagnoses:
        for gap in item.get("gaps", []):
            gap_counts[gap] = gap_counts.get(gap, 0) + 1
        dimension_scores.setdefault(item["dimension"], []).append(item["score"])
    top_gaps = [
        gap for gap, _ in sorted(gap_counts.items(), key=lambda pair: pair[1], reverse=True)[:5]
    ]
    candidate = get_candidate(session["candidate_id"])
    jd_result = (
        match_jd(candidate["resume_text"], session["jd_text"])
        if session["interview_type"] == "job" and session["jd_text"]
        else None
    )
    report = {
        "session_id": session_id,
        "status": session["status"],
        "interview_type": session["interview_type"],
        "difficulty": session["difficulty"],
        "average_score": average,
        "answered_count": len(session["answers"]),
        "top_gaps": top_gaps,
        "dimension_scores": {
            key: round(sum(values) / len(values)) for key, values in dimension_scores.items()
        },
        "diagnoses": diagnoses,
        "jd_match": jd_result,
        "agents": session["agents"],
        "summary": "已形成完整面试报告。优先修复高频差距，再针对低分能力维度重复练习。",
    }
    responsibility.record(
        decision,
        outcome="completed",
        output={"average_score": average, "answered_count": len(session["answers"])},
    )
    return report
