"""LiveCV 与 VALID 责任鉴权侧车的薄集成层。

鉴权只发生在 Agent 真正读取知识库、生成简历或执行面试动作的边界，
不会进入提示词和推理循环。每个业务实体都绑定独立 Agent、工作单和收窄授权。
"""

from __future__ import annotations

import threading
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from valid_agent.crypto import CompactTokenSigner, HMACKeyRing
from valid_agent.errors import AuthorizationDenied
from valid_agent.models import AuthorizationDecision
from valid_agent.sdk import AgentCredential, unverified_token_claims
from valid_agent.service import AgentAuthority
from valid_agent.store import SQLiteStore
from valid_agent.vault import FileKeyVault

from .config import settings
from .database import connect, decode_json

DEFAULT_SUBJECT = "local-user"


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class ResponsibilityManager:
    """把业务实体映射为可授权、可追溯的 Agent 身份。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._ready = False
        self._closed = False
        self.vault: FileKeyVault | None = None
        self.authority: AgentAuthority | None = None
        self.principal_id = ""
        self.orchestrator_id = ""

    def initialize(self) -> None:
        with self._lock:
            if self._ready and not self._closed:
                return
            data_dir = settings.responsibility_dir
            vault = FileKeyVault(data_dir / "keys")
            vault.initialize()
            token_keys = HMACKeyRing({"livecv-authority-v1": vault.authority_secret()})
            agent_keys = HMACKeyRing(vault.agent_keys())
            authority = AgentAuthority(
                SQLiteStore(data_dir / "responsibility.db"),
                CompactTokenSigner(token_keys, "livecv-authority-v1"),
                agent_keys,
                audience="livecv-agent-gateway",
            )
            self.vault = vault
            self.authority = authority
            self.principal_id = self._ensure_principal(DEFAULT_SUBJECT, "本机用户")
            self.orchestrator_id = self._ensure_orchestrator(self.principal_id)
            self._ready = True
            self._closed = False

    def close(self) -> None:
        with self._lock:
            if self._ready and not self._closed and self.authority:
                self.authority.close()
                self._closed = True
                self._ready = False

    def _require(self) -> tuple[FileKeyVault, AgentAuthority]:
        if not self._ready:
            self.initialize()
        if not self.vault or not self.authority:
            raise RuntimeError("责任鉴权系统初始化失败")
        return self.vault, self.authority

    def _ensure_principal(self, external_subject: str, display_name: str) -> str:
        assert self.authority
        with self.authority.store.connect() as db:
            row = db.execute(
                "SELECT id FROM principals WHERE external_subject = ?", (external_subject,)
            ).fetchone()
        if row:
            return str(row["id"])
        return self.authority.register_principal(
            external_subject=external_subject,
            display_name=display_name,
        ).id

    def ensure_principal(self, external_subject: str, display_name: str = "") -> str:
        """把应用层用户标识解析为 VALID principal。"""

        self._require()
        subject = external_subject.strip() or DEFAULT_SUBJECT
        with self._lock:
            return self._ensure_principal(subject, display_name.strip() or subject)

    def _ensure_orchestrator(self, principal_id: str) -> str:
        assert self.authority and self.vault
        with self.authority.store.connect() as db:
            row = db.execute(
                """
                SELECT id FROM agents
                WHERE principal_id = ? AND name = 'LiveCV Orchestrator'
                ORDER BY created_at LIMIT 1
                """,
                (principal_id,),
            ).fetchone()
        if row:
            return str(row["id"])
        key_id, secret = self.vault.provision_agent_key()
        self.authority.agent_keys.add(key_id, secret)
        return self.authority.register_agent(
            principal_id=principal_id,
            name="LiveCV Orchestrator",
            key_id=key_id,
            model_fingerprint="livecv-orchestrator/v1.3",
        ).id

    def _credential(self, agent_id: str) -> AgentCredential:
        vault, authority = self._require()
        agent = authority.store.get_agent(agent_id)
        secret = vault.agent_keys().get(agent.key_id)
        if not secret:
            raise RuntimeError(f"Agent {agent_id} 的本地密钥不可用")
        if not authority.agent_keys.contains(agent.key_id):
            authority.agent_keys.add(agent.key_id, secret)
        return AgentCredential(agent.id, agent.key_id, secret)

    def binding(self, entity_type: str, entity_id: str, role: str) -> dict[str, Any] | None:
        with connect() as db:
            row = db.execute(
                """
                SELECT * FROM agent_bindings
                WHERE entity_type = ? AND entity_id = ? AND role = ?
                """,
                (entity_type, entity_id, role),
            ).fetchone()
        if not row:
            return None
        result = dict(row)
        result["capabilities"] = decode_json(result.pop("capabilities_json"), [])
        result["resources"] = decode_json(result.pop("resources_json"), [])
        return result

    def bind_agent(
        self,
        *,
        entity_type: str,
        entity_id: str,
        role: str,
        name: str,
        capabilities: list[str],
        resources: list[str],
        purpose: str,
        principal_id: str | None = None,
        risk_level: str = "low",
    ) -> dict[str, Any]:
        """创建子 Agent，并通过根 Agent 签出不能扩权的委派。"""

        existing = self.binding(entity_type, entity_id, role)
        if existing:
            return existing
        vault, authority = self._require()
        owner = principal_id or self.principal_id
        with self._lock:
            existing = self.binding(entity_type, entity_id, role)
            if existing:
                return existing
            orchestrator_id = self._ensure_orchestrator(owner)
            key_id, secret = vault.provision_agent_key()
            authority.agent_keys.add(key_id, secret)
            agent = authority.register_agent(
                principal_id=owner,
                name=name,
                key_id=key_id,
                parent_agent_id=orchestrator_id,
                model_fingerprint=f"livecv-{role}/v1.3",
            )
            work_order = authority.create_work_order(
                principal_id=owner,
                created_by_agent_id=orchestrator_id,
                title=f"{entity_type}:{entity_id}:{role}",
                purpose=purpose,
                approval_evidence=f"LiveCV UI/API 创建 {entity_type}:{entity_id}",
                risk_level=risk_level,
                ttl_seconds=365 * 24 * 3600,
            )
            root_token = authority.issue_root_mandate(
                work_order_id=work_order.id,
                subject_agent_id=orchestrator_id,
                capabilities=capabilities,
                resources=resources,
                ttl_seconds=365 * 24 * 3600,
                max_depth=2,
            )
            delegation_body = authority.delegation_body(
                subject_agent_id=agent.id,
                capabilities=capabilities,
                resources=resources,
                limits=None,
                constraints={"entity_type": entity_type, "entity_id": entity_id, "role": role},
                ttl_seconds=365 * 24 * 3600,
            )
            proof = self._credential(orchestrator_id).create_proof(
                root_token,
                action="valid:delegate",
                resource=f"work-order:{work_order.id}",
                body=delegation_body,
            )
            child_token = authority.delegate(
                parent_token=root_token,
                delegator_proof=proof,
                **delegation_body,
            )
            claims = unverified_token_claims(child_token)
            binding_id = f"binding-{agent.id}"
            with connect() as db:
                db.execute(
                        """
                        INSERT INTO agent_bindings(
                            id, entity_type, entity_id, role, principal_id, agent_id,
                            work_order_id, mandate_id, mandate_token,
                            capabilities_json, resources_json, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            binding_id,
                            entity_type,
                            entity_id,
                            role,
                            owner,
                            agent.id,
                            work_order.id,
                            claims["jti"],
                            child_token,
                            __import__("json").dumps(capabilities, ensure_ascii=False),
                            __import__("json").dumps(resources, ensure_ascii=False),
                            _now_iso(),
                        ),
                    )
        result = self.binding(entity_type, entity_id, role)
        if not result:
            raise RuntimeError("Agent 绑定写入失败")
        return result

    def authorize(
        self,
        *,
        entity_type: str,
        entity_id: str,
        role: str,
        action: str,
        resource: str,
        body: Any,
        metadata: dict[str, Any] | None = None,
    ) -> AuthorizationDecision:
        binding = self.binding(entity_type, entity_id, role)
        if not binding:
            raise AuthorizationDenied("业务实体尚未绑定 Agent", code="agent_not_bound")
        _, authority = self._require()
        proof = self._credential(binding["agent_id"]).create_proof(
            binding["mandate_token"],
            action=action,
            resource=resource,
            body=body,
        )
        decision = authority.authorize_action(
            token=binding["mandate_token"],
            proof=proof,
            action=action,
            resource=resource,
            body=body,
            metadata=metadata,
        )
        if not decision.allowed:
            raise AuthorizationDenied(decision.reason, code=decision.code)
        return decision

    def record(
        self,
        decision: AuthorizationDecision,
        *,
        outcome: str,
        output: Any,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        _, authority = self._require()
        authority.record_action_result(
            decision,
            outcome=outcome,
            output=output,
            metadata=metadata,
        )

    def entity_agents(self, entity_type: str, entity_id: str) -> list[dict[str, Any]]:
        _, authority = self._require()
        with connect() as db:
            rows = db.execute(
                """
                SELECT * FROM agent_bindings
                WHERE entity_type = ? AND entity_id = ? ORDER BY created_at
                """,
                (entity_type, entity_id),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            agent = authority.store.get_agent(item["agent_id"])
            result.append(
                {
                    "binding_id": item["id"],
                    "entity_type": entity_type,
                    "entity_id": entity_id,
                    "role": item["role"],
                    "agent": asdict(agent),
                    "work_order_id": item["work_order_id"],
                    "mandate_id": item["mandate_id"],
                    "capabilities": decode_json(item["capabilities_json"], []),
                    "resources": decode_json(item["resources_json"], []),
                }
            )
        return result

    def retire_entity(self, entity_type: str, entity_id: str) -> None:
        """撤销业务实体的全部活跃授权，并移除本地令牌副本。"""

        _, authority = self._require()
        with connect() as db:
            rows = db.execute(
                """
                SELECT mandate_id, principal_id FROM agent_bindings
                WHERE entity_type = ? AND entity_id = ?
                """,
                (entity_type, entity_id),
            ).fetchall()
        for row in rows:
            actor = self._ensure_orchestrator(row["principal_id"])
            authority.revoke_mandate(row["mandate_id"], actor_agent_id=actor)
        with connect() as db:
            db.execute(
                "DELETE FROM agent_bindings WHERE entity_type = ? AND entity_id = ?",
                (entity_type, entity_id),
            )

    def report(self, work_order_id: str) -> dict[str, Any]:
        _, authority = self._require()
        return authority.responsibility_report(work_order_id)

    def verify(self) -> dict[str, Any]:
        _, authority = self._require()
        authority.audit.flush()
        return authority.store.verify_audit_chain()

    def health(self) -> dict[str, Any]:
        _, authority = self._require()
        return authority.health()


responsibility = ResponsibilityManager()
