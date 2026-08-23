"""Agent-side proof generation and gateway-side offline authorization."""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from typing import Any

from .crypto import (
    CompactTokenSigner,
    HMACKeyRing,
    sign_action_proof,
    verify_action_proof,
)
from .errors import AuthorizationDenied, ReplayDetected, TokenError, ValidError
from .models import ActionProof, AuthorizationDecision
from .policy import capability_allowed, normalize_resource, requires_durable_audit, resource_allowed
from .util import b64url_decode, hash_body, new_id, new_nonce, sha256_hex, unix_time


def unverified_token_claims(token: str) -> dict[str, Any]:
    """Read claims only to construct a proof; never use this for authorization."""

    parts = token.split(".")
    if len(parts) != 3:
        raise TokenError("token must have three compact segments")
    try:
        value = json.loads(b64url_decode(parts[1]))
    except (ValueError, json.JSONDecodeError) as error:
        raise TokenError("token claims cannot be decoded") from error
    if not isinstance(value, dict):
        raise TokenError("token claims must be an object")
    return value


@dataclass(slots=True)
class AgentCredential:
    agent_id: str
    key_id: str
    secret: bytes

    def create_proof(
        self,
        token: str,
        *,
        action: str,
        resource: str,
        body: bytes | str | Any | None = None,
        body_sha256: str | None = None,
        timestamp: int | None = None,
        nonce: str | None = None,
    ) -> ActionProof:
        claims = unverified_token_claims(token)
        fields = {
            "agent_id": self.agent_id,
            "key_id": self.key_id,
            "mandate_id": claims.get("jti", ""),
            "action": action,
            "resource": normalize_resource(resource),
            "body_sha256": body_sha256 or hash_body(body),
            "timestamp": timestamp if timestamp is not None else unix_time(),
            "nonce": nonce or new_nonce(),
        }
        keyring = HMACKeyRing({self.key_id: self.secret})
        signature = sign_action_proof(keyring, self.key_id, fields)
        return ActionProof(signature=signature, **fields)


class RevocationRegistry:
    """In-memory revocation snapshot updated by the control plane."""

    def __init__(self, initial: set[str] | None = None) -> None:
        self._values = set(initial or set())
        self._lock = threading.RLock()

    def revoke(self, mandate_id: str) -> None:
        with self._lock:
            self._values.add(mandate_id)

    def intersects(self, lineage: list[str]) -> bool:
        with self._lock:
            return not self._values.isdisjoint(lineage)

    def snapshot(self) -> set[str]:
        with self._lock:
            return set(self._values)


class OfflineAuthorizer:
    """Network-free token + proof validator intended for tool boundaries."""

    def __init__(
        self,
        token_signer: CompactTokenSigner,
        agent_keys: HMACKeyRing,
        revocations: RevocationRegistry | None = None,
        *,
        audience: str = "valid-tool-gateway",
        clock_skew_seconds: int = 60,
        token_cache_size: int = 4096,
    ) -> None:
        self.token_signer = token_signer
        self.agent_keys = agent_keys
        self.revocations = revocations or RevocationRegistry()
        self.audience = audience
        self.clock_skew_seconds = max(0, clock_skew_seconds)
        self.token_cache_size = max(16, token_cache_size)
        self._token_cache: dict[str, dict[str, Any]] = {}
        self._nonce_expiry: dict[str, int] = {}
        self._action_counts: dict[str, int] = {}
        self._lock = threading.RLock()

    def _claims(self, token: str, now: int) -> dict[str, Any]:
        cache_key = sha256_hex(token)
        with self._lock:
            claims = self._token_cache.get(cache_key)
        if claims is None:
            claims = self.token_signer.verify(token)
            with self._lock:
                if len(self._token_cache) >= self.token_cache_size:
                    self._token_cache.pop(next(iter(self._token_cache)))
                self._token_cache[cache_key] = claims
        required = {
            "aud",
            "jti",
            "sub",
            "iat",
            "nbf",
            "exp",
            "work_order_id",
            "accountable_principal_id",
            "capabilities",
            "resources",
            "delegation",
            "lineage",
            "cnf",
            "risk_level",
        }
        if not required.issubset(claims):
            raise TokenError("token is missing required claims")
        if claims["aud"] != self.audience:
            raise AuthorizationDenied("token audience is not accepted", code="bad_audience")
        if now + self.clock_skew_seconds < int(claims["nbf"]):
            raise AuthorizationDenied("token is not active yet", code="token_not_yet_valid")
        if now - self.clock_skew_seconds >= int(claims["exp"]):
            raise AuthorizationDenied("token has expired", code="token_expired")
        lineage = claims["lineage"]
        if not isinstance(lineage, list) or claims["jti"] not in lineage:
            raise TokenError("token delegation lineage is malformed")
        if self.revocations.intersects(lineage):
            raise AuthorizationDenied(
                "this mandate or one of its ancestors was revoked",
                code="mandate_revoked",
            )
        return claims

    def _check_replay(self, proof: ActionProof, now: int, token_expiry: int) -> None:
        replay_key = f"{proof.agent_id}:{proof.nonce}"
        with self._lock:
            if len(self._nonce_expiry) > 8192:
                self._nonce_expiry = {
                    key: expiry for key, expiry in self._nonce_expiry.items() if expiry >= now
                }
            if replay_key in self._nonce_expiry:
                raise ReplayDetected("action proof nonce was already used")
            self._nonce_expiry[replay_key] = token_expiry

    def _consume_local_limits(self, claims: dict[str, Any]) -> None:
        """Enforce limits that have safe, network-free local semantics."""

        max_actions = claims.get("limits", {}).get("max_actions")
        if max_actions is None:
            return
        mandate_id = claims["jti"]
        with self._lock:
            current = self._action_counts.get(mandate_id, 0)
            if current >= max_actions:
                raise AuthorizationDenied(
                    "mandate max_actions limit was reached",
                    code="limit_exceeded",
                )
            self._action_counts[mandate_id] = current + 1

    def _verify(
        self,
        token: str,
        proof: ActionProof,
        *,
        action: str,
        resource: str,
        body_sha256: str,
        check_scope: bool,
    ) -> tuple[dict[str, Any], bool]:
        now = unix_time()
        claims = self._claims(token, now)
        normalized_resource = normalize_resource(resource)
        if proof.agent_id != claims["sub"]:
            raise AuthorizationDenied("proof agent is not the mandate subject", code="wrong_agent")
        if proof.mandate_id != claims["jti"]:
            raise AuthorizationDenied("proof is bound to another mandate", code="wrong_mandate")
        expected_key_id = claims["cnf"].get("key_id")
        if proof.key_id != expected_key_id:
            raise AuthorizationDenied("proof key is not bound to the mandate", code="wrong_key")
        if abs(now - proof.timestamp) > self.clock_skew_seconds:
            raise AuthorizationDenied(
                "proof timestamp is outside the accepted window",
                code="stale_proof",
            )
        if proof.action != action:
            raise AuthorizationDenied(
                "proof action does not match the request",
                code="action_mismatch",
            )
        if normalize_resource(proof.resource) != normalized_resource:
            raise AuthorizationDenied(
                "proof resource does not match the request",
                code="resource_mismatch",
            )
        if proof.body_sha256 != body_sha256:
            raise AuthorizationDenied(
                "proof body hash does not match the request",
                code="body_mismatch",
            )
        if not verify_action_proof(
            self.agent_keys,
            proof.key_id,
            proof.unsigned_fields(),
            proof.signature,
        ):
            raise AuthorizationDenied("agent proof signature is invalid", code="bad_proof")
        self._check_replay(proof, now, int(claims["exp"]))
        if check_scope:
            if not capability_allowed(claims["capabilities"], action):
                raise AuthorizationDenied(
                    "capability is outside the mandate",
                    code="capability_denied",
                )
            if not resource_allowed(claims["resources"], normalized_resource):
                raise AuthorizationDenied("resource is outside the mandate", code="resource_denied")
            self._consume_local_limits(claims)
        durable = requires_durable_audit(action, claims["risk_level"])
        return claims, durable

    def evaluate(
        self,
        token: str,
        proof: ActionProof,
        *,
        action: str,
        resource: str,
        body_sha256: str,
        check_scope: bool = True,
    ) -> AuthorizationDecision:
        started = time.perf_counter_ns()
        try:
            claims, durable = self._verify(
                token,
                proof,
                action=action,
                resource=resource,
                body_sha256=body_sha256,
                check_scope=check_scope,
            )
        except ValidError as error:
            return AuthorizationDecision(
                allowed=False,
                code=error.code,
                reason=str(error),
                elapsed_ns=time.perf_counter_ns() - started,
            )
        return AuthorizationDecision(
            allowed=True,
            code="allowed",
            reason="token, scope, proof, freshness, and revocation checks passed",
            elapsed_ns=time.perf_counter_ns() - started,
            authorization_id=new_id("authz"),
            principal_id=claims["accountable_principal_id"],
            agent_id=claims["sub"],
            work_order_id=claims["work_order_id"],
            mandate_id=claims["jti"],
            durable_audit=durable,
            claims=claims,
        )
