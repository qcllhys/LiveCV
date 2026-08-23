"""把诊断结果导出为 Markdown。PDF 由浏览器打印生成，避免服务端字体问题。"""

from __future__ import annotations

from typing import Any


def interview_markdown(candidate: dict[str, Any], report: dict[str, Any]) -> str:
    lines = [
        f"# {candidate['name']} - LiveCV 模拟面试报告",
        "",
        f"- 目标岗位：{candidate['target_role'] or '未填写'}",
        f"- 综合得分：{report['average_score']} / 100",
        f"- 完成题数：{report['answered_count']}",
        "",
        "## 高频差距",
        "",
    ]
    lines.extend(f"- {gap}" for gap in report["top_gaps"])
    if not report["top_gaps"]:
        lines.append("- 暂无足够诊断数据")
    for index, item in enumerate(report["diagnoses"], 1):
        lines.extend(
            [
                "",
                f"## 第 {index} 题：{item['dimension']}",
                "",
                f"- 得分：{item['score']} / 100",
                f"- 差距：{'；'.join(item.get('gaps', []))}",
                f"- 建议：{'；'.join(item.get('suggestions', []))}",
            ]
        )
    lines.extend(
        [
            "",
            "## 下一步",
            "",
            "优先修复高频差距，并围绕低分能力维度重复完成“回答—诊断—改写”。",
            "",
            "> 本报告由 LiveCV v1.3 生成。",
        ]
    )
    return "\n".join(lines)
