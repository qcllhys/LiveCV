"""Control plane and responsibility service for VALID."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from .audit import AsyncAuditWriter
from .crypto import CompactTokenSigner, HMACKeyRing, generate_secret
from .errors import AuthorizationDenied, PolicyViolation
from .models import ActionProof, AgentIdentity, AuthorizationDecision, Principal, WorkOrder
from .policy import (
    assert_delegation_subset,
    merge_narrower_limits,
    normalize_resource,
    validate_limits,
)
from .sdk import AgentCredential, OfflineAuthorizer, RevocationRegistry
from .store import SQLiteStore
from .util import hash_body, iso_now, new_id, sha256_hex, unix_time


class AgentAuthority:
    """Independent authority; it never calls an LLM or enters the reasoning loop."""

    def __init__(
        self,
        store: SQLiteStore,
        token_signer: CompactTokenSigner,
        agent_keys: HMACKeyRing,
        *,
        audience: str = "valid-tool-gateway",
        audit_writer: AsyncAuditWriter | None = None,
    ) -> None:
        self.store = store
        self.token_signer = token_signer
        self.agent_keys = agent_keys
        self.audience = audience
        self.revocations = RevocationRegistry(store.revoked_mandate_ids())
        self.authorizer = OfflineAuthorizer(
            token_signer,
            agent_keys,
            self.revocations,
            audience=audience,
        )
        self.audit = audit_writer or AsyncAuditWriter(store)
        self._owns_audit_writer = audit_writer is None

    def close(self) -> None:
        if self._owns_audit_writer:
            self.audit.close()

    def _event(
        self,
        event_type: str,
        *,
        work_order_id: str | None = None,
        mandate_id: str | None = None,
        principal_id: str | None = None,
        agent_id: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        safe_payload = payload or {}
        return {
            "event_id": new_id("evt"),
            "event_type": event_type,
            "occurred_at": iso_now(),
            "work_order_id": work_order_id,
            "mandate_id": mandate_id,
            "principal_id": principal_id,
            "agent_id": agent_id,
            "payload": safe_payload,
            "payload_hash": sha256_hex(safe_payload),
        }

    def register_principal(
        self,
        *,
        external_subject: str,
        display_name: str,
        principal_id: str | None = None,
    ) -> Principal:
        if not external_subject.strip() or not display_name.strip():
            raise ValueError("external_subject and display_name are required")
        principal = Principal(
            id=principal_id or new_id("principal"),
            external_subject=external_subject.strip(),
            display_name=display_name.strip(),
            status="active",
            created_at=iso_now(),
        )
        self.store.add_principal(principal)
        self.audit.submit(
            self._event(
                "principal.registered",
                principal_id=principal.id,
                payload={"external_subject_hash": sha256_hex(principal.external_subject)},
            ),
            durable=True,
        )
        return principal

    def register_agent(
        self,
        *,
        principal_id: str,
        name: str,
        key_id: str,
        parent_agent_id: str | None = None,
        model_fingerprint: str = "",
        agent_id: str | None = None,
    ) -> AgentIdentity:
        principal = self.store.get_principal(principal_id)
        if principal.status != "active":
            raise PolicyViolation("principal is not active")
        if not self.agent_keys.contains(key_id):
            raise PolicyViolation("agent key must be loaded into the sidecar keyring first")
        if parent_agent_id:
            parent = self.store.get_agent(parent_agent_id)
            if parent.principal_id != principal_id:
                raise PolicyViolation("identity parent must belong to the same principal")
        agent = AgentIdentity(
            id=agent_id or new_id("agent"),
            principal_id=principal_id,
            name=name.strip(),
            key_id=key_id,
            parent_agent_id=parent_agent_id,
            model_fingerprint=model_fingerprint,
            status="active",
            created_at=iso_now(),
        )
        self.store.add_agent(agent)
        self.audit.submit(
            self._event(
                "agent.registered",
                principal_id=principal_id,
                agent_id=agent.id,
                payload={
                    "key_id": key_id,
                    "parent_agent_id": parent_agent_id,
                    "model_fingerprint": model_fingerprint,
                },
            ),
            durable=True,
        )
        return agent

    def provision_agent(
        self,
        *,
        principal_id: str,
        name: str,
        parent_agent_id: str | None = None,
        model_fingerprint: str = "",
    ) -> tuple[AgentIdentity, AgentCredential]:
        secret = generate_secret()
        key_id = new_id("key")
        self.agent_keys.add(key_id, secret)
        agent = self.register_agent(
            principal_id=principal_id,
            name=name,
            key_id=key_id,
            parent_agent_id=parent_agent_id,
            model_fingerprint=model_fingerprint,
        )
        return agent, AgentCredential(agent.id, key_id, secret)

    def create_work_order(
        self,
        *,
        principal_id: str,
        created_by_agent_id: str,
        title: str,
        purpose: str,
        approval_evidence: str,
        risk_level: str = "low",
        ttl_seconds: int = 3600,
    ) -> WorkOrder:
        if risk_level not in {"low", "medium", "high", "critical"}:
            raise ValueError("risk_level must be low, medium, high, or critical")
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        agent = self.store.get_agent(created_by_agent_id)
        if agent.principal_id != principal_id or agent.status != "active":
            raise PolicyViolation("work order creator is not an active agent of the principal")
        now = unix_time()
        work_order = WorkOrder(
            id=new_id("work"),
            principal_id=principal_id,
            created_by_agent_id=created_by_agent_id,
            title=title.strip(),
            purpose_hash=sha256_hex(purpose),
            approval_evidence_hash=sha256_hex(approval_evidence),
            risk_level=risk_level,  # type: ignore[arg-type]
            status="active",
            created_at=iso_now(),
            expires_at=now + ttl_seconds,
        )
        self.store.add_work_order(work_order)
        self.audit.submit(
            self._event(
                "work_order.approved",
                work_order_id=work_order.id,
                principal_id=principal_id,
                agent_id=created_by_agent_id,
                payload={
                    "title": work_order.title,
                    "purpose_hash": work_order.purpose_hash,
                    "approval_evidence_hash": work_order.approval_evidence_hash,
                    "risk_level": risk_level,
                    "expires_at": work_order.expires_at,
                },
            ),
            durable=True,
        )
        return work_order

    def _issue_token(self, claims: dict[str, Any]) -> str:
        token = self.token_signer.issue(claims)
        self.store.add_mandate(claims, sha256_hex(token))
        self.audit.submit(
            self._event(
                "mandate.issued",
                work_order_id=claims["work_order_id"],
                mandate_id=claims["jti"],
                principal_id=claims["accountable_principal_id"],
                agent_id=claims["sub"],
                payload={
                    "issuer_agent_id": claims.get("iss_agent_id"),
                    "subject_agent_id": claims["sub"],
                    "capabilities": claims["capabilities"],
                    "resources": claims["resources"],
                    "limits": claims["limits"],
                    "depth": claims["delegation"]["depth"],
                    "expires_at": claims["exp"],
                },
            ),
            durable=True,
        )
        return token

    def issue_root_mandate(
        self,
        *,
        work_order_id: str,
        subject_agent_id: str,
        capabilities: list[str],
        resources: list[str],
        limits: dict[str, int | float] | None = None,
        constraints: dict[str, Any] | None = None,
        ttl_seconds: int = 900,
        max_depth: int = 2,
    ) -> str:
        work_order = self.store.get_work_order(work_order_id)
        subject = self.store.get_agent(subject_agent_id)
        now = unix_time()
        if work_order.status != "active" or work_order.expires_at <= now:
            raise PolicyViolation("work order is not active")
        if subject.status != "active":
            raise PolicyViolation("subject agent is not active")
        if not capabilities or not resources:
            raise PolicyViolation("a mandate requires capabilities and resources")
        if ttl_seconds <= 0 or max_depth < 0:
            raise ValueError("ttl_seconds must be positive and max_depth cannot be negative")
        mandate_id = new_id("mandate")
        expires_at = min(now + ttl_seconds, work_order.expires_at)
        constraints_value = constraints or {}
        claims = {
            "schema": "valid-mandate/v1",
            "iss": "valid-authority",
            "iss_agent_id": work_order.created_by_agent_id,
            "sub": subject.id,
            "aud": self.audience,
            "jti": mandate_id,
            "iat": now,
            "nbf": now,
            "exp": expires_at,
            "work_order_id": work_order.id,
            "accountable_principal_id": work_order.principal_id,
            "executor_principal_id": subject.principal_id,
            "purpose_hash": work_order.purpose_hash,
            "risk_level": work_order.risk_level,
            "capabilities": sorted(set(capabilities)),
            "resources": sorted({normalize_resource(value) for value in resources}),
            "limits": validate_limits(limits),
            "constraints": constraints_value,
            "constraints_hash": sha256_hex(constraints_value),
            "cnf": {"key_id": subject.key_id},
            "delegation": {"parent_id": None, "depth": 0, "max_depth": max_depth},
            "lineage": [mandate_id],
        }
        return self._issue_token(claims)

    @staticmethod
    def delegation_body(
        *,
        subject_agent_id: str,
        capabilities: list[str],
        resources: list[str],
        limits: dict[str, int | float] | None,
        constraints: dict[str, Any] | None,
        ttl_seconds: int,
    ) -> dict[str, Any]:
        return {
            "subject_agent_id": subject_agent_id,
            "capabilities": sorted(set(capabilities)),
            "resources": sorted({normalize_resource(value) for value in resources}),
            "limits": limits or {},
            "constraints": constraints or {},
            "ttl_seconds": ttl_seconds,
        }

    def delegate(
        self,
        *,
        parent_token: str,
        delegator_proof: ActionProof,
        subject_agent_id: str,
        capabilities: list[str],
        resources: list[str],
        limits: dict[str, int | float] | None = None,
        constraints: dict[str, Any] | None = None,
        ttl_seconds: int = 600,
    ) -> str:
        parent_unverified = self.token_signer.verify(parent_token)
        work_resource = f"work-order:{parent_unverified['work_order_id']}"
        request_body = self.delegation_body(
            subject_agent_id=subject_agent_id,
            capabilities=capabilities,
            resources=resources,
            limits=limits,
            constraints=constraints,
            ttl_seconds=ttl_seconds,
        )
        decision = self.authorizer.evaluate(
            parent_token,
            delegator_proof,
            action="valid:delegate",
            resource=work_resource,
            body_sha256=hash_body(request_body),
            check_scope=False,
        )
        if not decision.allowed:
            raise AuthorizationDenied(decision.reason, code=decision.code)
        parent = decision.claims
        delegation = parent["delegation"]
        depth = int(delegation["depth"]) + 1
        if depth > int(delegation["max_depth"]):
            raise PolicyViolation("maximum delegation depth was reached")
        assert_delegation_subset(
            parent["capabilities"],
            parent["resources"],
            capabilities,
            resources,
        )
        child_limits = merge_narrower_limits(parent["limits"], limits)
        parent_constraints = dict(parent.get("constraints", {}))
        for name, value in (constraints or {}).items():
            if name in parent_constraints and parent_constraints[name] != value:
                raise PolicyViolation(f"delegation cannot override constraint {name}")
            parent_constraints[name] = value
        subject = self.store.get_agent(subject_agent_id)
        if subject.status != "active":
            raise PolicyViolation("delegatee agent is not active")
        now = unix_time()
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        expires_at = min(now + ttl_seconds, int(parent["exp"]))
        if expires_at <= now:
            raise PolicyViolation("parent mandate has expired")
        mandate_id = new_id("mandate")
        claims = {
            **{
                key: parent[key]
                for key in (
                    "schema",
                    "iss",
                    "aud",
                    "work_order_id",
                    "accountable_principal_id",
                    "purpose_hash",
                    "risk_level",
                )
            },
            "iss_agent_id": parent["sub"],
            "sub": subject.id,
            "jti": mandate_id,
            "iat": now,
            "nbf": now,
            "exp": expires_at,
            "executor_principal_id": subject.principal_id,
            "capabilities": sorted(set(capabilities)),
            "resources": sorted({normalize_resource(value) for value in resources}),
            "limits": child_limits,
            "constraints": parent_constraints,
            "constraints_hash": sha256_hex(parent_constraints),
            "cnf": {"key_id": subject.key_id},
            "delegation": {
                "parent_id": parent["jti"],
                "depth": depth,
                "max_depth": int(delegation["max_depth"]),
            },
            "lineage": [*parent["lineage"], mandate_id],
        }
        return self._issue_token(claims)

    def revoke_mandate(self, mandate_id: str, *, actor_agent_id: str) -> None:
        claims = self.store.get_mandate_claims(mandate_id)
        actor = self.store.get_agent(actor_agent_id)
        if actor.id not in {claims.get("iss_agent_id"), claims["sub"]} and (
            actor.principal_id != claims["accountable_principal_id"]
        ):
            raise PolicyViolation("actor cannot revoke this mandate")
        self.store.revoke_mandate(mandate_id)
        self.revocations.revoke(mandate_id)
        self.audit.submit(
            self._event(
                "mandate.revoked",
                work_order_id=claims["work_order_id"],
                mandate_id=mandate_id,
                principal_id=claims["accountable_principal_id"],
                agent_id=actor_agent_id,
                payload={"revoked_mandate_id": mandate_id},
            ),
            durable=True,
        )

    def authorize_action(
        self,
        *,
        token: str,
        proof: ActionProof,
        action: str,
        resource: str,
        body: bytes | str | Any | None = None,
        body_sha256: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> AuthorizationDecision:
        digest = body_sha256 or hash_body(body)
        decision = self.authorizer.evaluate(
            token,
            proof,
            action=action,
            resource=resource,
            body_sha256=digest,
        )
        event = self._event(
            "action.authorized" if decision.allowed else "action.denied",
            work_order_id=decision.work_order_id,
            mandate_id=decision.mandate_id,
            principal_id=decision.principal_id,
            agent_id=decision.agent_id or proof.agent_id,
            payload={
                "authorization_id": decision.authorization_id,
                "action": action,
                "resource": normalize_resource(resource),
                "body_sha256": digest,
                "proof_nonce_hash": sha256_hex(proof.nonce),
                "decision_code": decision.code,
                "metadata_hash": sha256_hex(metadata or {}),
            },
        )
        self.audit.submit(event, durable=decision.durable_audit)
        return decision

    def record_action_result(
        self,
        decision: AuthorizationDecision,
        *,
        outcome: str,
        output: bytes | str | Any | None = None,
        output_sha256: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        if not decision.allowed or not decision.authorization_id:
            raise AuthorizationDenied("cannot record a result for a denied action")
        self.audit.submit(
            self._event(
                "action.result",
                work_order_id=decision.work_order_id,
                mandate_id=decision.mandate_id,
                principal_id=decision.principal_id,
                agent_id=decision.agent_id,
                payload={
                    "authorization_id": decision.authorization_id,
                    "outcome": outcome,
                    "output_hash": output_sha256 or hash_body(output),
                    "metadata_hash": sha256_hex(metadata or {}),
                },
            ),
            durable=decision.durable_audit,
        )

    def responsibility_report(self, work_order_id: str) -> dict[str, Any]:
        self.audit.flush()
        work_order = self.store.get_work_order(work_order_id)
        principal = self.store.get_principal(work_order.principal_id)
        mandates = self.store.list_mandates(work_order_id)
        events = self.store.audit_events(work_order_id)
        delegator_ids = sorted(
            {
                item["issuer_agent_id"]
                for item in mandates
                if item["parent_id"] and item["issuer_agent_id"]
            }
        )
        executor_ids = sorted(
            {
                item["event"].get("agent_id")
                for item in events
                if item["event"]["event_type"] in {"action.authorized", "action.result"}
                and item["event"].get("agent_id")
            }
        )
        delegators = [asdict(self.store.get_agent(agent_id)) for agent_id in delegator_ids]
        executors = [asdict(self.store.get_agent(agent_id)) for agent_id in executor_ids]
        return {
            "work_order": {
                "id": work_order.id,
                "title": work_order.title,
                "purpose_hash": work_order.purpose_hash,
                "approval_evidence_hash": work_order.approval_evidence_hash,
                "risk_level": work_order.risk_level,
                "status": work_order.status,
                "expires_at": work_order.expires_at,
            },
            "responsibility": {
                "accountable_principal": {
                    "id": principal.id,
                    "external_subject": principal.external_subject,
                    "display_name": principal.display_name,
                    "basis": "approved the root work order and its maximum scope",
                },
                "delegators": delegators,
                "executors": executors,
                "authority": {
                    "system": "VALID",
                    "basis": (
                        "signed scope and preserved verification evidence; "
                        "does not claim task success"
                    ),
                },
            },
            "delegation_chain": [
                {
                    "mandate_id": item["id"],
                    "parent_id": item["parent_id"],
                    "issuer_agent_id": item["issuer_agent_id"],
                    "subject_agent_id": item["subject_agent_id"],
                    "depth": item["depth"],
                    "capabilities": item["claims"]["capabilities"],
                    "resources": item["claims"]["resources"],
                    "expires_at": item["expires_at"],
                    "revoked_at": item["revoked_at"],
                }
                for item in mandates
            ],
            "events": events,
            "audit_integrity": self.store.verify_audit_chain(),
        }

    def health(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "version": "0.1.0",
            "database": "ready",
            "loaded_agent_keys": len(self.agent_keys.key_ids()),
            "revoked_mandates": len(self.revocations.snapshot()),
            "audit": self.audit.stats(),
        }

    def __enter__(self) -> AgentAuthority:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
