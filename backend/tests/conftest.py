from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from app.candidate_agent import create_candidate
from app.config import settings
from app.database import init_database
from app.responsibility import responsibility


@pytest.fixture(autouse=True)
def isolated_database(tmp_path: Path):
    """每个测试使用独立数据库，避免测试之间互相污染。"""

    object.__setattr__(settings, "database_path", tmp_path / "test.db")
    responsibility.close()
    object.__setattr__(settings, "responsibility_dir", tmp_path / "responsibility")
    object.__setattr__(settings, "llm_api_key", "")
    object.__setattr__(settings, "enable_embeddings", False)
    object.__setattr__(settings, "trust_principal_header", False)
    init_database()
    responsibility.initialize()
    yield
    responsibility.close()


@pytest.fixture()
def sample_resume() -> str:
    return """
张小明
目标岗位：AI 应用开发工程师

项目经历
LiveCV 可对话简历系统
我负责设计 FastAPI 后端与 SQLite FTS5 简历检索，使用 RAG 约束候选人回答。
通过流式接口把首段反馈控制在 1 秒内，测试覆盖率达到 85%。

实习经历
在示例科技公司参与智能客服项目，负责接口开发、故障排查与 Docker 部署。

专业技能
Python、FastAPI、SQLite、Docker、RAG、React、Next.js
""".strip()


@pytest.fixture()
def candidate(sample_resume: str) -> dict:
    return asyncio.run(
        create_candidate(
            sample_resume,
            name="张小明",
            target_role="AI 应用开发工程师",
        )
    )
