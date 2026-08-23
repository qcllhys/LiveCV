"""面试回答诊断。

评分采用透明规则，确保无模型密钥也可用；如需更强语义判断，可在此文件追加
模型校准，但不要改变接口返回结构。
"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from .candidate_agent import now_iso
from .database import connect

DIMENSIONS = [
    "技术深度",
    "业务理解",
    "沟通表达",
    "问题解决",
    "项目经验",
    "系统设计",
    "成长潜力",
]

TECH_WORDS = (
    "架构",
    "接口",
    "数据库",
    "并发",
    "缓存",
    "性能",
    "算法",
    "模型",
    "部署",
    "测试",
    "代码",
    "API",
    "RAG",
)
ACTION_WORDS = ("负责", "设计", "实现", "优化", "重构", "排查", "解决", "主导", "协作")
RESULT_WORDS = ("提升", "降低", "缩短", "达到", "上线", "稳定", "结果", "最终")
STRUCTURE_WORDS = ("背景", "目标", "任务", "首先", "然后", "最后", "结果")


def classify_dimension(question: str) -> str:
    lowered = question.lower()
    mapping = [
        ("系统设计", ("系统设计", "架构", "高并发", "扩展")),
        ("技术深度", ("原理", "技术", "代码", "算法", "模型")),
        ("业务理解", ("业务", "用户", "指标", "价值")),
        ("问题解决", ("问题", "故障", "困难", "冲突", "排查")),
        ("成长潜力", ("学习", "成长", "不足", "规划")),
        ("沟通表达", ("沟通", "协作", "团队")),
    ]
    for dimension, words in mapping:
        if any(word in lowered for word in words):
            return dimension
    return "项目经验"


def diagnose(question: str, answer: str) -> dict[str, Any]:
    text = answer.strip()
    length_score = min(20, round(len(text) / 12))
    action_hits = sum(word in text for word in ACTION_WORDS)
    result_hits = sum(word in text for word in RESULT_WORDS)
    structure_hits = sum(word in text for word in STRUCTURE_WORDS)
    tech_hits = sum(word.lower() in text.lower() for word in TECH_WORDS)
    numbers = re.findall(r"\d+(?:\.\d+)?\s*(?:%|万|亿|ms|秒|分钟|人|次|个)?", text)

    structure = min(20, 6 + structure_hits * 3 + action_hits * 2)
    evidence = min(20, 5 + len(numbers) * 5 + result_hits * 3)
    relevance_terms = set(re.findall(r"[\u4e00-\u9fff]{2,}|[A-Za-z]{3,}", question.lower()))
    answer_terms = set(re.findall(r"[\u4e00-\u9fff]{2,}|[A-Za-z]{3,}", text.lower()))
    overlap = len(relevance_terms & answer_terms)
    relevance = min(20, 8 + overlap * 3)
    depth = min(20, 5 + tech_hits * 2 + action_hits * 2)
    score = min(100, length_score + structure + evidence + relevance + depth)

    gaps: list[str] = []
    suggestions: list[str] = []
    if len(text) < 100:
        gaps.append("回答偏短，关键上下文和行动细节不足")
        suggestions.append("补充背景、目标、你的行动和最终结果")
    if action_hits == 0:
        gaps.append("个人贡献不清晰")
        suggestions.append("使用“我设计/实现/推动”说明你本人做了什么")
    if not numbers:
        gaps.append("缺少量化结果")
        suggestions.append("补充时延、规模、效率、准确率或业务指标")
    if result_hits == 0:
        gaps.append("没有形成结果闭环")
        suggestions.append("用一句话明确方案最后产生了什么影响")
    if tech_hits == 0 and classify_dimension(question) in {"技术深度", "系统设计"}:
        gaps.append("技术取舍和实现原理不足")
        suggestions.append("说明候选方案、选择理由、代价与验证方式")

    highlights = []
    if action_hits:
        highlights.append("包含明确的个人行动")
    if numbers:
        highlights.append(f"包含 {len(numbers)} 处量化信息")
    if structure_hits >= 2:
        highlights.append("表达具有一定结构")

    return {
        "score": score,
        "dimension": classify_dimension(question),
        "subscores": {
            "完整度": length_score,
            "结构化": structure,
            "证据与量化": evidence,
            "问题相关性": relevance,
            "技术与行动深度": depth,
        },
        "gaps": gaps or ["暂无明显硬伤，可继续追问边界条件和复盘"],
        "suggestions": suggestions or ["进一步补充方案取舍和可复用经验"],
        "highlights": highlights or ["回答与问题有基本关联"],
        "improved_outline": [
            "一句话说明背景与目标",
            "明确自己的职责和限制条件",
            "分步骤说明行动及技术取舍",
            "用量化结果收尾并给出复盘",
        ],
        "analysis_trace": [
            "识别题目对应的能力维度",
            "检查回答长度、STAR 结构和个人行动",
            "检查技术关键词、量化证据和结果闭环",
            "汇总可执行的补强建议",
        ],
    }


def save_diagnosis(
    question: str,
    answer: str,
    result: dict[str, Any],
    candidate_id: str | None = None,
    session_id: str | None = None,
) -> str:
    diagnosis_id = str(uuid.uuid4())
    with connect() as db:
        db.execute(
            """
            INSERT INTO diagnoses(
                id, candidate_id, session_id, question, answer,
                dimension, score, result_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                diagnosis_id,
                candidate_id,
                session_id,
                question,
                answer,
                result["dimension"],
                result["score"],
                json.dumps(result, ensure_ascii=False),
                now_iso(),
            ),
        )
    return diagnosis_id
