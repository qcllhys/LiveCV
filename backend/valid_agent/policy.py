"""Capability, resource, delegation, and durability policy."""

from __future__ import annotations

import posixpath
from collections.abc import Mapping, Sequence
from urllib.parse import urlsplit, urlunsplit

from .errors import PolicyViolation

HIGH_RISK_VERBS = {
    "admin",
    "delete",
    "execute",
    "publish",
    "purchase",
    "send",
    "transfer",
    "write",
}


def _pattern_implies(parent: str, child: str, separator: str = ":") -> bool:
    if parent == "*" or parent == child:
        return True
    if parent.endswith(f"{separator}*"):
        prefix = parent[: -len("*")]
        return child.startswith(prefix)
    return False


def capability_allowed(grants: Sequence[str], required: str) -> bool:
    return any(_pattern_implies(grant, required) for grant in grants)


def capabilities_subset(parent: Sequence[str], child: Sequence[str]) -> bool:
    return bool(child) and all(capability_allowed(parent, value) for value in child)


def normalize_resource(resource: str) -> str:
    if resource == "*":
        return resource
    wildcard = resource.endswith("*")
    raw = resource[:-1] if wildcard else resource
    parsed = urlsplit(raw)
    if parsed.scheme:
        path = posixpath.normpath(parsed.path or "/")
        if parsed.path.endswith("/") and not path.endswith("/"):
            path += "/"
        normalized = urlunsplit(
            (parsed.scheme.lower(), parsed.netloc.lower(), path, parsed.query, "")
        )
    else:
        normalized = posixpath.normpath(raw)
    return normalized + ("*" if wildcard else "")


def resource_allowed(grants: Sequence[str], required: str) -> bool:
    normalized_required = normalize_resource(required)
    for grant in grants:
        normalized_grant = normalize_resource(grant)
        if normalized_grant == "*" or normalized_grant == normalized_required:
            return True
        if normalized_grant.endswith("*"):
            if normalized_required.startswith(normalized_grant[:-1]):
                return True
    return False


def resources_subset(parent: Sequence[str], child: Sequence[str]) -> bool:
    return bool(child) and all(resource_allowed(parent, value) for value in child)


def merge_narrower_limits(
    parent: Mapping[str, int | float],
    requested: Mapping[str, int | float] | None,
) -> dict[str, int | float]:
    child = dict(parent)
    for name, value in (requested or {}).items():
        _validate_limit(name, value)
        if name in parent and value > parent[name]:
            raise PolicyViolation(f"delegation cannot increase limit {name}")
        child[name] = value
    return child


def validate_limits(limits: Mapping[str, int | float] | None) -> dict[str, int | float]:
    result = dict(limits or {})
    for name, value in result.items():
        _validate_limit(name, value)
    return result


def _validate_limit(name: str, value: int | float) -> None:
    if not name.strip():
        raise PolicyViolation("limit name cannot be empty")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PolicyViolation(f"limit {name} must be numeric")
    if value < 0:
        raise PolicyViolation(f"limit {name} cannot be negative")
    if name == "max_actions" and not isinstance(value, int):
        raise PolicyViolation("limit max_actions must be an integer")


def assert_delegation_subset(
    parent_capabilities: Sequence[str],
    parent_resources: Sequence[str],
    child_capabilities: Sequence[str],
    child_resources: Sequence[str],
) -> None:
    if not capabilities_subset(parent_capabilities, child_capabilities):
        raise PolicyViolation("delegated capabilities exceed the parent mandate")
    if not resources_subset(parent_resources, child_resources):
        raise PolicyViolation("delegated resources exceed the parent mandate")


def requires_durable_audit(capability: str, risk_level: str) -> bool:
    verb = capability.rsplit(":", 1)[-1].lower()
    return risk_level in {"high", "critical"} or verb in HIGH_RISK_VERBS
