"""SQLite 数据库。

每个函数都获取一个短连接，避免跨线程共享连接。SQLite FTS5 保存简历分块，
普通表保存候选人、会话和诊断历史。
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .config import settings


def _database_path() -> Path:
    path = settings.database_path
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    path = _database_path()
    connection = sqlite3.connect(path, timeout=30)
    try:
        path.chmod(0o600)
    except OSError:
        # 某些挂载卷不支持 POSIX 权限；不应因此阻断应用启动。
        pass
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    try:
        yield connection
        connection.commit()
    finally:
        connection.close()


def init_database() -> None:
    with connect() as db:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS candidates (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                target_role TEXT NOT NULL DEFAULT '',
                resume_text TEXT NOT NULL,
                jd_text TEXT NOT NULL DEFAULT '',
                profile_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS resume_chunks (
                id TEXT PRIMARY KEY,
                candidate_id TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
                source TEXT NOT NULL,
                title TEXT NOT NULL,
                position INTEGER NOT NULL,
                content TEXT NOT NULL,
                embedding_json TEXT
            );

            CREATE VIRTUAL TABLE IF NOT EXISTS resume_chunks_fts USING fts5(
                chunk_id UNINDEXED,
                candidate_id UNINDEXED,
                title,
                content,
                tokenize = 'unicode61'
            );

            CREATE TABLE IF NOT EXISTS conversations (
                id TEXT PRIMARY KEY,
                candidate_id TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                evidence_json TEXT NOT NULL DEFAULT '[]',
                trace_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS diagnoses (
                id TEXT PRIMARY KEY,
                candidate_id TEXT,
                session_id TEXT,
                question TEXT NOT NULL,
                answer TEXT NOT NULL,
                dimension TEXT NOT NULL,
                score INTEGER NOT NULL,
                result_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS interview_sessions (
                id TEXT PRIMARY KEY,
                candidate_id TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
                mode TEXT NOT NULL,
                status TEXT NOT NULL,
                current_index INTEGER NOT NULL DEFAULT 0,
                questions_json TEXT NOT NULL,
                answers_json TEXT NOT NULL DEFAULT '[]',
                diagnoses_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS resume_drafts (
                id TEXT PRIMARY KEY,
                principal_id TEXT NOT NULL,
                name TEXT NOT NULL DEFAULT '',
                target_role TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'collecting',
                profile_json TEXT NOT NULL DEFAULT '{}',
                resume_markdown TEXT NOT NULL DEFAULT '',
                candidate_id TEXT REFERENCES candidates(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS resume_draft_messages (
                id TEXT PRIMARY KEY,
                draft_id TEXT NOT NULL REFERENCES resume_drafts(id) ON DELETE CASCADE,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS agent_bindings (
                id TEXT PRIMARY KEY,
                entity_type TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                role TEXT NOT NULL,
                principal_id TEXT NOT NULL,
                agent_id TEXT NOT NULL,
                work_order_id TEXT NOT NULL,
                mandate_id TEXT NOT NULL,
                mandate_token TEXT NOT NULL,
                capabilities_json TEXT NOT NULL,
                resources_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(entity_type, entity_id, role)
            );

            CREATE INDEX IF NOT EXISTS idx_chunks_candidate
                ON resume_chunks(candidate_id, position);
            CREATE INDEX IF NOT EXISTS idx_messages_conversation
                ON messages(conversation_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_diagnoses_candidate
                ON diagnoses(candidate_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_draft_messages
                ON resume_draft_messages(draft_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_agent_bindings_entity
                ON agent_bindings(entity_type, entity_id, role);
            """
        )
        # v1.1 数据库可以原地迁移。SQLite 的 ADD COLUMN 会保留已有数据。
        columns = {
            row["name"]
            for row in db.execute("PRAGMA table_info(interview_sessions)").fetchall()
        }
        additions = {
            "interview_type": "TEXT NOT NULL DEFAULT 'resume'",
            "jd_text": "TEXT NOT NULL DEFAULT ''",
            "difficulty": "TEXT NOT NULL DEFAULT 'medium'",
            "focus_json": "TEXT NOT NULL DEFAULT '[]'",
        }
        for name, definition in additions.items():
            if name not in columns:
                db.execute(f"ALTER TABLE interview_sessions ADD COLUMN {name} {definition}")


def get_app_setting(key: str, default: Any = None) -> Any:
    """读取一项本地运行时配置。"""

    with connect() as db:
        row = db.execute(
            "SELECT value_json FROM app_settings WHERE key = ?",
            (key,),
        ).fetchone()
    return decode_json(row["value_json"], default) if row else default


def set_app_setting(key: str, value: Any) -> None:
    """原子写入一项本地运行时配置。"""

    payload = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    now = datetime.now(UTC).isoformat()
    with connect() as db:
        db.execute(
            """
            INSERT INTO app_settings(key, value_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value_json = excluded.value_json,
                updated_at = excluded.updated_at
            """,
            (key, payload, now),
        )


def rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(row) for row in rows]


def decode_json(value: str | None, default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return default
