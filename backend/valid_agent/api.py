"""Standalone FastAPI control plane and tool-gateway API."""

from __future__ import annotations

import os
import secrets
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .crypto import CompactTokenSigner, HMACKeyRing
from .errors import ValidError
from .models import ActionProof, AuthorizationDecision
from .service import AgentAuthority
from .store import SQLiteStore
from .util import b64url_encode
from .vault import FileKeyVault


class PrincipalCreate(BaseModel):
    external_subject: str
    display_name: str


class AgentCreate(BaseModel):
    principal_id: str
    name: str
    parent_agent_id: str | None = None
    model_fingerprint: str = ""


class WorkOrderCreate(BaseModel):
    principal_id: str
    created_by_agent_id: str
    title: str
    purpose: str
    approval_evidence: str
    risk_level: str = "low"
    ttl_seconds: int = Field(default=3600, gt=0)


class RootMandateCreate(BaseModel):
    work_order_id: str
    subject_agent_id: str
    capabilities: list[str]
    resources: list[str]
    limits: dict[str, int | float] = Field(default_factory=dict)
    constraints: dict[str, Any] = Field(default_factory=dict)
    ttl_seconds: int = Field(default=900, gt=0)
    max_depth: int = Field(default=2, ge=0)


class DelegationCreate(BaseModel):
    parent_token: str
    delegator_proof: dict[str, Any]
    subject_agent_id: str
    capabilities: list[str]
    resources: list[str]
    limits: dict[str, int | float] = Field(default_factory=dict)
    constraints: dict[str, Any] = Field(default_factory=dict)
    ttl_seconds: int = Field(default=600, gt=0)


class ActionAuthorization(BaseModel):
    token: str
    proof: dict[str, Any]
    action: str
    resource: str
    body_sha256: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class ActionResult(BaseModel):
    authorization_id: str
    outcome: str
    output_sha256: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class RevokeRequest(BaseModel):
    actor_agent_id: str


def create_app(
    authority: AgentAuthority,
    *,
    admin_token: str,
    key_vault: FileKeyVault | None = None,
    close_authority_on_shutdown: bool = False,
) -> FastAPI:
    decisions: dict[str, AuthorizationDecision] = {}

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        if close_authority_on_shutdown:
            authority.close()

    app = FastAPI(
        title="VALID Agent Authority",
        version="0.1.0",
        description="Independent identity, delegation, authorization, and responsibility sidecar.",
        lifespan=lifespan,
    )

    def require_admin(
        supplied: Annotated[str | None, Header(alias="X-VALID-Admin")] = None,
    ) -> None:
        if not supplied or not secrets.compare_digest(supplied, admin_token):
            raise HTTPException(status_code=401, detail="invalid VALID admin token")

    admin = Depends(require_admin)

    @app.exception_handler(ValidError)
    async def valid_error_handler(_, error: ValidError) -> JSONResponse:
        return JSONResponse(
            status_code=409 if error.code in {"conflict", "policy_violation"} else 400,
            content={"error": error.code, "detail": str(error)},
        )

    @app.get("/health")
    def health() -> dict[str, Any]:
        return authority.health()

    @app.post("/v1/admin/principals", status_code=201, dependencies=[admin])
    def create_principal(request: PrincipalCreate) -> dict[str, Any]:
        return asdict(authority.register_principal(**request.model_dump()))

    @app.post("/v1/admin/agents", status_code=201, dependencies=[admin])
    def create_agent(request: AgentCreate) -> dict[str, Any]:
        if key_vault:
            key_id, secret = key_vault.provision_agent_key()
            authority.agent_keys.add(key_id, secret)
            agent = authority.register_agent(key_id=key_id, **request.model_dump())
        else:
            agent, credential = authority.provision_agent(**request.model_dump())
            secret = credential.secret
        return {
            "agent": asdict(agent),
            "credential_once": {
                "agent_id": agent.id,
                "key_id": agent.key_id,
                "secret_b64": b64url_encode(secret),
            },
        }

    @app.post("/v1/admin/work-orders", status_code=201, dependencies=[admin])
    def create_work_order(request: WorkOrderCreate) -> dict[str, Any]:
        return asdict(authority.create_work_order(**request.model_dump()))

    @app.post("/v1/admin/mandates/root", status_code=201, dependencies=[admin])
    def create_root_mandate(request: RootMandateCreate) -> dict[str, str]:
        return {"token": authority.issue_root_mandate(**request.model_dump())}

    @app.post("/v1/mandates/delegate", status_code=201)
    def create_delegation(request: DelegationCreate) -> dict[str, str]:
        values = request.model_dump()
        values["delegator_proof"] = ActionProof.from_dict(values["delegator_proof"])
        return {"token": authority.delegate(**values)}

    @app.post("/v1/actions/authorize")
    def authorize_action(request: ActionAuthorization) -> dict[str, Any]:
        decision = authority.authorize_action(
            token=request.token,
            proof=ActionProof.from_dict(request.proof),
            action=request.action,
            resource=request.resource,
            body_sha256=request.body_sha256,
            metadata=request.metadata,
        )
        if decision.allowed and decision.authorization_id:
            decisions[decision.authorization_id] = decision
        return decision.public_dict()

    @app.post("/v1/actions/result", status_code=202)
    def action_result(request: ActionResult) -> dict[str, str]:
        decision = decisions.pop(request.authorization_id, None)
        if decision is None:
            raise HTTPException(status_code=404, detail="authorization handle not found")
        authority.record_action_result(
            decision,
            outcome=request.outcome,
            output_sha256=request.output_sha256,
            metadata=request.metadata,
        )
        return {"status": "accepted"}

    @app.post("/v1/admin/mandates/{mandate_id}/revoke", dependencies=[admin])
    def revoke_mandate(mandate_id: str, request: RevokeRequest) -> dict[str, str]:
        authority.revoke_mandate(mandate_id, actor_agent_id=request.actor_agent_id)
        return {"status": "revoked", "mandate_id": mandate_id}

    @app.get("/v1/admin/responsibility/{work_order_id}", dependencies=[admin])
    def responsibility_report(work_order_id: str) -> dict[str, Any]:
        return authority.responsibility_report(work_order_id)

    @app.get("/v1/admin/audit/verify", dependencies=[admin])
    def verify_audit() -> dict[str, Any]:
        authority.audit.flush()
        return authority.store.verify_audit_chain()

    return app


def create_default_app() -> FastAPI:
    data_dir = Path(os.getenv("VALID_DATA_DIR", "~/.valid-agent")).expanduser()
    vault = FileKeyVault(data_dir)
    vault.initialize()
    token_keys = HMACKeyRing({"authority-v1": vault.authority_secret()})
    agent_keys = HMACKeyRing(vault.agent_keys())
    authority = AgentAuthority(
        SQLiteStore(data_dir / "valid.db"),
        CompactTokenSigner(token_keys, "authority-v1"),
        agent_keys,
    )
    return create_app(
        authority,
        admin_token=vault.admin_token(),
        key_vault=vault,
        close_authority_on_shutdown=True,
    )
