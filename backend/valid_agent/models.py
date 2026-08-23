"""Typed domain records used by storage, SDK, and API layers."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

RiskLevel = Literal["low", "medium", "high", "critical"]


@dataclass(frozen=True, slots=True)
class Principal:
    id: str
    external_subject: str
    display_name: str
    status: str
    created_at: str


@dataclass(frozen=True, slots=True)
class AgentIdentity:
    id: str
    principal_id: str
    name: str
    key_id: str
    parent_agent_id: str | None
    model_fingerprint: str
    status: str
    created_at: str


@dataclass(frozen=True, slots=True)
class WorkOrder:
    id: str
    principal_id: str
    created_by_agent_id: str
    title: str
    purpose_hash: str
    approval_evidence_hash: str
    risk_level: RiskLevel
    status: str
    created_at: str
    expires_at: int


@dataclass(frozen=True, slots=True)
class ActionProof:
    agent_id: str
    key_id: str
    mandate_id: str
    action: str
    resource: str
    body_sha256: str
    timestamp: int
    nonce: str
    signature: str

    def unsigned_fields(self) -> dict[str, Any]:
        values = asdict(self)
        values.pop("signature")
        return values

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> ActionProof:
        return cls(**value)


@dataclass(slots=True)
class AuthorizationDecision:
    allowed: bool
    code: str
    reason: str
    elapsed_ns: int
    authorization_id: str | None = None
    principal_id: str | None = None
    agent_id: str | None = None
    work_order_id: str | None = None
    mandate_id: str | None = None
    durable_audit: bool = False
    claims: dict[str, Any] = field(default_factory=dict, repr=False)

    def public_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "code": self.code,
            "reason": self.reason,
            "elapsed_ns": self.elapsed_ns,
            "authorization_id": self.authorization_id,
            "principal_id": self.principal_id,
            "agent_id": self.agent_id,
            "work_order_id": self.work_order_id,
            "mandate_id": self.mandate_id,
            "durable_audit": self.durable_audit,
        }
