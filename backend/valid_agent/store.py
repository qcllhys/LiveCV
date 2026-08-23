"""SQLite persistence with WAL mode and a tamper-evident audit chain."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .errors import AuditIntegrityError, ConflictError, NotFoundError
from .models import AgentIdentity, Principal, WorkOrder
from .util import canonical_json, iso_now, sha256_hex


class SQLiteStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).expanduser().resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = NORMAL")
        try:
            self.path.chmod(0o600)
        except OSError:
            pass
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    def init_schema(self) -> None:
        with self.connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS principals (
                    id TEXT PRIMARY KEY,
                    external_subject TEXT NOT NULL UNIQUE,
                    display_name TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agents (
                    id TEXT PRIMARY KEY,
                    principal_id TEXT NOT NULL REFERENCES principals(id),
                    name TEXT NOT NULL,
                    key_id TEXT NOT NULL UNIQUE,
                    parent_agent_id TEXT REFERENCES agents(id),
                    model_fingerprint TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS work_orders (
                    id TEXT PRIMARY KEY,
                    principal_id TEXT NOT NULL REFERENCES principals(id),
                    created_by_agent_id TEXT NOT NULL REFERENCES agents(id),
                    title TEXT NOT NULL,
                    purpose_hash TEXT NOT NULL,
                    approval_evidence_hash TEXT NOT NULL,
                    risk_level TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS mandates (
                    id TEXT PRIMARY KEY,
                    parent_id TEXT REFERENCES mandates(id),
                    work_order_id TEXT NOT NULL REFERENCES work_orders(id),
                    accountable_principal_id TEXT NOT NULL REFERENCES principals(id),
                    issuer_agent_id TEXT REFERENCES agents(id),
                    subject_agent_id TEXT NOT NULL REFERENCES agents(id),
                    capabilities_json TEXT NOT NULL,
                    resources_json TEXT NOT NULL,
                    limits_json TEXT NOT NULL,
                    constraints_hash TEXT NOT NULL,
                    depth INTEGER NOT NULL,
                    max_depth INTEGER NOT NULL,
                    issued_at INTEGER NOT NULL,
                    expires_at INTEGER NOT NULL,
                    revoked_at TEXT,
                    token_hash TEXT NOT NULL UNIQUE,
                    claims_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS audit_events (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT NOT NULL UNIQUE,
                    previous_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL UNIQUE,
                    work_order_id TEXT,
                    mandate_id TEXT,
                    principal_id TEXT,
                    agent_id TEXT,
                    event_type TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    event_json TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_agents_principal
                    ON agents(principal_id, created_at);
                CREATE INDEX IF NOT EXISTS idx_work_orders_principal
                    ON work_orders(principal_id, created_at);
                CREATE INDEX IF NOT EXISTS idx_mandates_work_order
                    ON mandates(work_order_id, depth, issued_at);
                CREATE INDEX IF NOT EXISTS idx_audit_work_order
                    ON audit_events(work_order_id, sequence);
                CREATE INDEX IF NOT EXISTS idx_audit_agent
                    ON audit_events(agent_id, sequence);
                """
            )

    def add_principal(self, principal: Principal) -> None:
        try:
            with self.connect() as db:
                db.execute(
                    """
                    INSERT INTO principals(id, external_subject, display_name, status, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        principal.id,
                        principal.external_subject,
                        principal.display_name,
                        principal.status,
                        principal.created_at,
                    ),
                )
        except sqlite3.IntegrityError as error:
            raise ConflictError("principal id or external subject already exists") from error

    def get_principal(self, principal_id: str) -> Principal:
        with self.connect() as db:
            row = db.execute("SELECT * FROM principals WHERE id = ?", (principal_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"principal not found: {principal_id}")
        return Principal(**dict(row))

    def add_agent(self, agent: AgentIdentity) -> None:
        try:
            with self.connect() as db:
                db.execute(
                    """
                    INSERT INTO agents(
                        id, principal_id, name, key_id, parent_agent_id,
                        model_fingerprint, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        agent.id,
                        agent.principal_id,
                        agent.name,
                        agent.key_id,
                        agent.parent_agent_id,
                        agent.model_fingerprint,
                        agent.status,
                        agent.created_at,
                    ),
                )
        except sqlite3.IntegrityError as error:
            raise ConflictError("agent id or key id already exists") from error

    def get_agent(self, agent_id: str) -> AgentIdentity:
        with self.connect() as db:
            row = db.execute("SELECT * FROM agents WHERE id = ?", (agent_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"agent not found: {agent_id}")
        return AgentIdentity(**dict(row))

    def get_agent_by_key(self, key_id: str) -> AgentIdentity:
        with self.connect() as db:
            row = db.execute("SELECT * FROM agents WHERE key_id = ?", (key_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"agent key not found: {key_id}")
        return AgentIdentity(**dict(row))

    def add_work_order(self, work_order: WorkOrder) -> None:
        try:
            with self.connect() as db:
                db.execute(
                    """
                    INSERT INTO work_orders(
                        id, principal_id, created_by_agent_id, title, purpose_hash,
                        approval_evidence_hash, risk_level, status, created_at, expires_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        work_order.id,
                        work_order.principal_id,
                        work_order.created_by_agent_id,
                        work_order.title,
                        work_order.purpose_hash,
                        work_order.approval_evidence_hash,
                        work_order.risk_level,
                        work_order.status,
                        work_order.created_at,
                        work_order.expires_at,
                    ),
                )
        except sqlite3.IntegrityError as error:
            raise ConflictError("work order already exists or references are invalid") from error

    def get_work_order(self, work_order_id: str) -> WorkOrder:
        with self.connect() as db:
            row = db.execute("SELECT * FROM work_orders WHERE id = ?", (work_order_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"work order not found: {work_order_id}")
        return WorkOrder(**dict(row))

    def set_work_order_status(self, work_order_id: str, status: str) -> None:
        with self.connect() as db:
            cursor = db.execute(
                "UPDATE work_orders SET status = ? WHERE id = ?",
                (status, work_order_id),
            )
        if cursor.rowcount != 1:
            raise NotFoundError(f"work order not found: {work_order_id}")

    def add_mandate(self, claims: dict[str, Any], token_hash: str) -> None:
        delegation = claims["delegation"]
        try:
            with self.connect() as db:
                db.execute(
                    """
                    INSERT INTO mandates(
                        id, parent_id, work_order_id, accountable_principal_id,
                        issuer_agent_id, subject_agent_id, capabilities_json,
                        resources_json, limits_json, constraints_hash, depth,
                        max_depth, issued_at, expires_at, token_hash, claims_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        claims["jti"],
                        delegation.get("parent_id"),
                        claims["work_order_id"],
                        claims["accountable_principal_id"],
                        claims.get("iss_agent_id"),
                        claims["sub"],
                        json.dumps(claims["capabilities"], separators=(",", ":")),
                        json.dumps(claims["resources"], separators=(",", ":")),
                        json.dumps(claims["limits"], separators=(",", ":")),
                        claims["constraints_hash"],
                        delegation["depth"],
                        delegation["max_depth"],
                        claims["iat"],
                        claims["exp"],
                        token_hash,
                        canonical_json(claims).decode("utf-8"),
                    ),
                )
        except sqlite3.IntegrityError as error:
            raise ConflictError("mandate already exists or references are invalid") from error

    def get_mandate_claims(self, mandate_id: str) -> dict[str, Any]:
        with self.connect() as db:
            row = db.execute(
                "SELECT claims_json FROM mandates WHERE id = ?", (mandate_id,)
            ).fetchone()
        if row is None:
            raise NotFoundError(f"mandate not found: {mandate_id}")
        return json.loads(row["claims_json"])

    def revoke_mandate(self, mandate_id: str) -> None:
        with self.connect() as db:
            cursor = db.execute(
                "UPDATE mandates SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
                (iso_now(), mandate_id),
            )
        if cursor.rowcount != 1:
            with self.connect() as db:
                exists = db.execute("SELECT 1 FROM mandates WHERE id = ?", (mandate_id,)).fetchone()
            if exists is None:
                raise NotFoundError(f"mandate not found: {mandate_id}")

    def revoked_mandate_ids(self) -> set[str]:
        with self.connect() as db:
            rows = db.execute("SELECT id FROM mandates WHERE revoked_at IS NOT NULL").fetchall()
        return {row["id"] for row in rows}

    def list_mandates(self, work_order_id: str) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute(
                """
                SELECT id, parent_id, issuer_agent_id, subject_agent_id, depth,
                       max_depth, issued_at, expires_at, revoked_at, claims_json
                FROM mandates
                WHERE work_order_id = ?
                ORDER BY depth, issued_at, id
                """,
                (work_order_id,),
            ).fetchall()
        return [
            {
                **{name: row[name] for name in row.keys() if name != "claims_json"},
                "claims": json.loads(row["claims_json"]),
            }
            for row in rows
        ]

    def append_audit_events(self, events: Sequence[dict[str, Any]]) -> list[str]:
        if not events:
            return []
        hashes: list[str] = []
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT event_hash FROM audit_events ORDER BY sequence DESC LIMIT 1"
            ).fetchone()
            previous_hash = row["event_hash"] if row else "0" * 64
            for event in events:
                serialized = canonical_json(event).decode("utf-8")
                event_hash = sha256_hex(
                    canonical_json({"event": event, "previous_hash": previous_hash})
                )
                db.execute(
                    """
                    INSERT INTO audit_events(
                        event_id, previous_hash, event_hash, work_order_id,
                        mandate_id, principal_id, agent_id, event_type,
                        occurred_at, event_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event["event_id"],
                        previous_hash,
                        event_hash,
                        event.get("work_order_id"),
                        event.get("mandate_id"),
                        event.get("principal_id"),
                        event.get("agent_id"),
                        event["event_type"],
                        event["occurred_at"],
                        serialized,
                    ),
                )
                hashes.append(event_hash)
                previous_hash = event_hash
        return hashes

    def audit_events(self, work_order_id: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM audit_events"
        parameters: tuple[Any, ...] = ()
        if work_order_id:
            query += " WHERE work_order_id = ?"
            parameters = (work_order_id,)
        query += " ORDER BY sequence"
        with self.connect() as db:
            rows = db.execute(query, parameters).fetchall()
        return [
            {
                "sequence": row["sequence"],
                "previous_hash": row["previous_hash"],
                "event_hash": row["event_hash"],
                "event": json.loads(row["event_json"]),
            }
            for row in rows
        ]

    def verify_audit_chain(self) -> dict[str, Any]:
        events = self.audit_events()
        previous_hash = "0" * 64
        for item in events:
            if item["previous_hash"] != previous_hash:
                raise AuditIntegrityError(f"audit chain broken before sequence {item['sequence']}")
            expected = sha256_hex(
                canonical_json({"event": item["event"], "previous_hash": previous_hash})
            )
            if item["event_hash"] != expected:
                raise AuditIntegrityError(
                    f"audit event hash mismatch at sequence {item['sequence']}"
                )
            previous_hash = expected
        return {
            "valid": True,
            "event_count": len(events),
            "head_hash": previous_hash,
        }
