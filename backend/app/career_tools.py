"""简历体检、JD 匹配和能力雷达。"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from .database import connect, decode_json
from .diagnosis import DIMENSIONS
from .resume_parser import split_resume


def _count_any(text: str, words: tuple[str, ...]) -> int:
    return sum(text.count(word) for word in words)


def analyze_resume(resume_text: str) -> dict[str, Any]:
    sections = []
    for chunk in split_resume(resume_text):
        text = chunk.content
        star_signals = _count_any(text, ("背景", "目标", "负责", "实现", "结果", "提升", "降低"))
        numbers = re.findall(r"\d+(?:\.\d+)?\s*(?:%|万|亿|ms|秒|分钟|人|次|个)", text)
        decisions = _count_any(text, ("选型", "取舍", "原因", "方案", "架构", "设计"))
        contributions = _count_any(text, ("我", "主导", "独立", "负责", "设计", "实现", "推动"))
        section_score = min(
            100,
            30
            + min(25, star_signals * 4)
            + min(20, len(numbers) * 6)
            + min(15, decisions * 4)
            + min(10, contributions * 2),
        )
        issues = []
        if star_signals < 3:
            issues.append("STAR 结构不完整")
        if not numbers:
            issues.append("缺少量化成果")
        if decisions == 0:
            issues.append("没有体现技术决策或方案取舍")
        if contributions == 0:
            issues.append("个人贡献边界不清晰")
        sections.append(
            {
                "title": chunk.title,
                "preview": text[:180],
                "score": section_score,
                "star": min(100, 35 + star_signals * 10),
                "quantification": min(100, len(numbers) * 25),
                "technical_decision": min(100, decisions * 20),
                "personal_contribution": min(100, contributions * 15),
                "issues": issues or ["信息较完整，可精简表述并突出最强结果"],
            }
        )

    overall = round(sum(item["score"] for item in sections) / max(1, len(sections)))
    return {
        "overall_score": overall,
        "sections": sections,
        "summary": (
            "建议优先修改低分段落，并让每段都包含：问题背景、本人行动、技术取舍、量化结果。"
        ),
        "analysis_trace": [
            "按简历标题和自然段切分",
            "逐段识别 STAR、数字、技术决策与个人贡献信号",
            "生成段落级问题和优先修改顺序",
        ],
    }


def _keywords(text: str) -> list[str]:
    english = re.findall(r"[A-Za-z][A-Za-z0-9+.#_-]{1,}", text.lower())
    chinese = re.findall(r"[\u4e00-\u9fff]{2,6}", text)
    stop = {
        "负责",
        "相关",
        "要求",
        "能力",
        "经验",
        "工作",
        "岗位",
        "优先",
        "以及",
        "能够",
        "熟悉",
        "掌握",
        "具备",
        "了解",
    }
    counter = Counter(word for word in english + chinese if word not in stop)
    return [word for word, _ in counter.most_common(40)]


def match_jd(resume_text: str, jd_text: str) -> dict[str, Any]:
    required = _keywords(jd_text)
    resume_lower = resume_text.lower()
    matched = [word for word in required if word.lower() in resume_lower]
    missing = [word for word in required if word.lower() not in resume_lower]
    coverage = round(len(matched) / max(1, len(required)) * 100)

    senior_signals = _count_any(
        jd_text, ("高级", "资深", "专家", "架构", "主导", "5年", "五年", "负责人")
    )
    if senior_signals >= 3:
        seniority = "高级 / 专家倾向"
    elif senior_signals >= 1:
        seniority = "中高级倾向"
    else:
        seniority = "初中级倾向"

    return {
        "coverage": coverage,
        "matched_keywords": matched[:20],
        "missing_keywords": missing[:20],
        "seniority": seniority,
        "advice": [f"把真实做过的“{word}”经历补充到最相关项目中" for word in missing[:5]]
        or ["关键词覆盖较好，继续增强结果量化与岗位动机"],
        "packaging_rules": [
            "只包装真实经历，不为了覆盖关键词虚构项目",
            "将最匹配 JD 的项目移到更靠前位置",
            "用业务结果解释技术关键词，而不是堆砌名词",
        ],
        "analysis_trace": [
            "提取 JD 高频技能、职责与职级信号",
            "与简历原文做大小写不敏感匹配",
            "计算覆盖率并生成缺失项的定向补强建议",
        ],
    }


def ability_radar(candidate_id: str) -> dict[str, Any]:
    scores: dict[str, list[int]] = {dimension: [] for dimension in DIMENSIONS}
    history: list[dict[str, Any]] = []
    with connect() as db:
        rows = db.execute(
            """
            SELECT dimension, score, result_json, created_at
            FROM diagnoses WHERE candidate_id = ? ORDER BY created_at
            """,
            (candidate_id,),
        ).fetchall()
    for row in rows:
        dimension = row["dimension"]
        if dimension in scores:
            scores[dimension].append(row["score"])
        history.append(
            {
                "dimension": dimension,
                "score": row["score"],
                "created_at": row["created_at"],
                "gaps": decode_json(row["result_json"], {}).get("gaps", []),
            }
        )
    dimensions = [
        {
            "name": dimension,
            "score": round(sum(values) / len(values)) if values else 50,
            "sample_count": len(values),
        }
        for dimension, values in scores.items()
    ]
    weakest = sorted(dimensions, key=lambda item: item["score"])[:3]
    learning_path = [
        {
            "dimension": item["name"],
            "priority": index + 1,
            "action": f"围绕“{item['name']}”完成 3 道题，并按 STAR + 量化结果复盘。",
        }
        for index, item in enumerate(weakest)
    ]
    return {"dimensions": dimensions, "learning_path": learning_path, "history": history[-30:]}
