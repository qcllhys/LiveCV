"""Domain errors with stable machine-readable error codes."""

from __future__ import annotations


class ValidError(Exception):
    """Base error for the VALID domain."""

    code = "valid_error"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code:
            self.code = code


class NotFoundError(ValidError):
    code = "not_found"


class ConflictError(ValidError):
    code = "conflict"


class PolicyViolation(ValidError):
    code = "policy_violation"


class TokenError(ValidError):
    code = "invalid_token"


class AuthorizationDenied(ValidError):
    code = "authorization_denied"


class ReplayDetected(AuthorizationDenied):
    code = "replay_detected"


class AuditIntegrityError(ValidError):
    code = "audit_integrity_error"
