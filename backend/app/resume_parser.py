"""简历文本提取、分段和基础画像生成。"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass

from docx import Document
from pypdf import PdfReader

SECTION_WORDS = (
    "教育",
    "工作",
    "实习",
    "项目",
    "技能",
    "证书",
    "荣誉",
    "经历",
    "简介",
    "优势",
    "education",
    "experience",
    "project",
    "skill",
    "summary",
)

SKILL_WORDS = (
    "Python",
    "Java",
    "TypeScript",
    "JavaScript",
    "Go",
    "Rust",
    "C++",
    "React",
    "Next.js",
    "Vue",
    "FastAPI",
    "Flask",
    "Spring",
    "MySQL",
    "PostgreSQL",
    "Redis",
    "SQLite",
    "Docker",
    "Kubernetes",
    "Linux",
    "RAG",
    "LangChain",
    "LangGraph",
    "PyTorch",
    "TensorFlow",
    "LLM",
    "Selenium",
    "JMeter",
)


@dataclass
class ResumeChunk:
    title: str
    content: str
    position: int
    source: str = "resume"


def extract_text(filename: str, content: bytes) -> str:
    """从常见简历格式中提取纯文本。"""

    suffix = filename.lower().rsplit(".", 1)[-1] if "." in filename else "txt"
    if suffix == "pdf":
        reader = PdfReader(io.BytesIO(content))
        return "\n".join(page.extract_text() or "" for page in reader.pages).strip()
    if suffix == "docx":
        document = Document(io.BytesIO(content))
        return "\n".join(paragraph.text for paragraph in document.paragraphs).strip()
    for encoding in ("utf-8", "gb18030"):
        try:
            return content.decode(encoding).strip()
        except UnicodeDecodeError:
            continue
    return content.decode("utf-8", errors="replace").strip()


def clean_text(text: str) -> str:
    text = text.replace("\x00", " ").replace("\r\n", "\n")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def _looks_like_heading(line: str) -> bool:
    lowered = line.lower().strip("：: ·|-")
    return len(line) <= 24 and any(word in lowered for word in SECTION_WORDS)


def split_resume(text: str, max_chars: int = 700) -> list[ResumeChunk]:
    """按标题和自然段切块；块不宜过大，便于检索到精确证据。"""

    text = clean_text(text)
    if not text:
        return []

    sections: list[tuple[str, list[str]]] = []
    current_title = "基本信息"
    current_lines: list[str] = []
    for line in text.splitlines():
        if _looks_like_heading(line):
            if current_lines:
                sections.append((current_title, current_lines))
            current_title = line.strip("：: ·|-")
            current_lines = []
        else:
            current_lines.append(line)
    if current_lines:
        sections.append((current_title, current_lines))

    chunks: list[ResumeChunk] = []
    position = 0
    for title, lines in sections:
        buffer = ""
        for line in lines:
            candidate = f"{buffer}\n{line}".strip()
            if buffer and len(candidate) > max_chars:
                chunks.append(ResumeChunk(title, buffer, position))
                position += 1
                buffer = line
            else:
                buffer = candidate
        if buffer:
            chunks.append(ResumeChunk(title, buffer, position))
            position += 1

    if not chunks:
        chunks.append(ResumeChunk("简历", text[:max_chars], 0))
    return chunks


def build_profile(text: str, supplied_name: str = "", target_role: str = "") -> dict:
    """用透明规则生成基础画像；复杂判断留给后续诊断功能。"""

    cleaned = clean_text(text)
    lines = cleaned.splitlines()
    first_line = next((line for line in lines if 1 < len(line) <= 24), "候选人")
    first_line = re.sub(r"^[#>*\-\s]+", "", first_line).strip() or "候选人"
    name = supplied_name.strip() or re.split(r"[\s|｜·]", first_line)[0]
    email_match = re.search(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", cleaned)
    phone_match = re.search(r"(?<!\d)1[3-9]\d{9}(?!\d)", cleaned)
    skills = [word for word in SKILL_WORDS if re.search(re.escape(word), cleaned, re.I)]
    number_matches = re.findall(r"(?<!\d)(\d+(?:\.\d+)?)\s*(%|万|亿|ms|秒|分钟|人|次)", cleaned)

    return {
        "name": name or "候选人",
        "target_role": target_role.strip(),
        "email": email_match.group(0) if email_match else "",
        "phone": phone_match.group(0) if phone_match else "",
        "skills": skills,
        "quantified_result_count": len(number_matches),
        "resume_characters": len(cleaned),
        "summary": f"{name or '候选人'}的简历已拆分为可检索知识片段。",
    }
