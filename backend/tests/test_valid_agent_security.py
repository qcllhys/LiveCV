from __future__ import annotations

from valid_agent.policy import (
    capabilities_subset,
    normalize_resource,
    resource_allowed,
    resources_subset,
)


def test_delegation_scope_can_only_narrow() -> None:
    assert capabilities_subset(["candidate:*"], ["candidate:answer"])
    assert not capabilities_subset(["candidate:answer"], ["candidate:delete"])
    assert resources_subset(
        ["candidate://alpha/*"],
        ["candidate://alpha/chat"],
    )
    assert not resources_subset(
        ["candidate://alpha/*"],
        ["candidate://beta/chat"],
    )


def test_resource_normalization_blocks_path_traversal_and_prefix_confusion() -> None:
    assert normalize_resource("candidate://alpha/a/../chat") == "candidate://alpha/chat"
    assert resource_allowed(["candidate://alpha/*"], "candidate://alpha/chat")
    assert not resource_allowed(["candidate://alpha/*"], "candidate://alphabet/chat")
    assert not resource_allowed(["candidate://alpha/private/*"], "candidate://alpha/chat")
