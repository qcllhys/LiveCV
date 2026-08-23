"""Small, dependency-free signing primitives for the sidecar trust domain.

The reference implementation intentionally uses HMAC-SHA256 so the hot path has
no network or external package dependency. Production deployments spanning more
than one trust domain should replace this module with the documented Ed25519/KMS
adapter; the token and proof interfaces remain unchanged.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
from collections.abc import Mapping
from typing import Any

from .errors import TokenError
from .util import b64url_decode, b64url_encode, canonical_json

TOKEN_TYPE = "VALID+JWT"
TOKEN_ALGORITHM = "HS256"
ACTION_PROOF_DOMAIN = b"VALID-ACTION-PROOF-V1\x00"


def generate_secret(size: int = 32) -> bytes:
    if size < 32:
        raise ValueError("secrets must contain at least 32 random bytes")
    return secrets.token_bytes(size)


class HMACKeyRing:
    """Thread-safe key registry.

    Key bytes must be supplied by a secret manager or a mode-0600 local key
    file. The SQLite responsibility database stores key identifiers only.
    """

    def __init__(self, keys: Mapping[str, bytes] | None = None) -> None:
        self._keys: dict[str, bytes] = {}
        self._lock = threading.RLock()
        for key_id, secret in (keys or {}).items():
            self.add(key_id, secret)

    def add(self, key_id: str, secret: bytes) -> None:
        if not key_id or any(character.isspace() for character in key_id):
            raise ValueError("key_id must be a non-empty token without whitespace")
        if len(secret) < 32:
            raise ValueError("HMAC secrets must contain at least 32 bytes")
        with self._lock:
            self._keys[key_id] = bytes(secret)

    def contains(self, key_id: str) -> bool:
        with self._lock:
            return key_id in self._keys

    def sign(self, key_id: str, payload: bytes) -> bytes:
        with self._lock:
            secret = self._keys.get(key_id)
        if secret is None:
            raise TokenError(f"unknown signing key: {key_id}", code="unknown_key")
        return hmac.new(secret, payload, hashlib.sha256).digest()

    def verify(self, key_id: str, payload: bytes, signature: bytes) -> bool:
        expected = self.sign(key_id, payload)
        return hmac.compare_digest(expected, signature)

    def key_ids(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._keys))


class CompactTokenSigner:
    """Issue and verify compact, canonical authority tokens."""

    def __init__(self, keyring: HMACKeyRing, default_key_id: str) -> None:
        if not keyring.contains(default_key_id):
            raise ValueError(f"default key does not exist: {default_key_id}")
        self.keyring = keyring
        self.default_key_id = default_key_id

    def issue(self, claims: Mapping[str, Any], *, key_id: str | None = None) -> str:
        kid = key_id or self.default_key_id
        header = {"alg": TOKEN_ALGORITHM, "kid": kid, "typ": TOKEN_TYPE, "v": 1}
        encoded_header = b64url_encode(canonical_json(header))
        encoded_claims = b64url_encode(canonical_json(dict(claims)))
        signing_input = f"{encoded_header}.{encoded_claims}".encode("ascii")
        signature = self.keyring.sign(kid, signing_input)
        return f"{encoded_header}.{encoded_claims}.{b64url_encode(signature)}"

    def verify(self, token: str, *, max_size: int = 32_768) -> dict[str, Any]:
        if len(token) > max_size:
            raise TokenError("token is too large", code="token_too_large")
        parts = token.split(".")
        if len(parts) != 3:
            raise TokenError("token must have three compact segments")
        encoded_header, encoded_claims, encoded_signature = parts
        try:
            header = json.loads(b64url_decode(encoded_header))
            claims = json.loads(b64url_decode(encoded_claims))
            signature = b64url_decode(encoded_signature)
        except (ValueError, json.JSONDecodeError) as error:
            raise TokenError("token encoding is invalid") from error
        if not isinstance(header, dict) or not isinstance(claims, dict):
            raise TokenError("token header and claims must be objects")
        if header.get("typ") != TOKEN_TYPE or header.get("alg") != TOKEN_ALGORITHM:
            raise TokenError("token type or algorithm is not accepted")
        key_id = header.get("kid")
        if not isinstance(key_id, str):
            raise TokenError("token key id is missing")
        signing_input = f"{encoded_header}.{encoded_claims}".encode("ascii")
        if not self.keyring.verify(key_id, signing_input, signature):
            raise TokenError("token signature is invalid", code="bad_signature")
        return claims


def sign_action_proof(keyring: HMACKeyRing, key_id: str, fields: Mapping[str, Any]) -> str:
    signature = keyring.sign(key_id, ACTION_PROOF_DOMAIN + canonical_json(dict(fields)))
    return b64url_encode(signature)


def verify_action_proof(
    keyring: HMACKeyRing,
    key_id: str,
    fields: Mapping[str, Any],
    encoded_signature: str,
) -> bool:
    try:
        signature = b64url_decode(encoded_signature)
    except ValueError:
        return False
    return keyring.verify(
        key_id,
        ACTION_PROOF_DOMAIN + canonical_json(dict(fields)),
        signature,
    )
