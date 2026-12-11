from pathlib import Path

import pytest

from serpens.ipc.authority import Authority, Peer


CAPABILITIES = Path(__file__).parents[2] / "examples/notes/capabilities.toml"


@pytest.mark.parametrize(
    ("window", "platform", "origin", "permission", "collection", "expected"),
    [
        ("main", "windows", "app", "notes:read", "personal", True),
        ("main", "windows", "app", "notes:read", "private", False),
        ("main", "windows", "app", "notes:read", "unknown", False),
        ("settings", "windows", "app", "notes:read", "personal", False),
        ("main", "windows", "external", "notes:read", "personal", False),
        ("main", "linux", "app", "notes:read", "personal", False),
        ("main", "windows", "app", "notes:observe", "personal", True),
        ("main", "windows", "app", "notes:observe", "private", False),
        ("main", "windows", "app", "unknown", "personal", False),
    ],
)
def test_exact_collection_authority(window, platform, origin, permission, collection, expected):
    authority = Authority.load(CAPABILITIES)
    assert authority.allows(Peer(window, platform, origin), permission, collection) is expected


def test_deny_wins_across_matching_capabilities():
    authority = Authority.parse(
        b'''[[capabilities]]
windows = ["main"]
platforms = ["windows"]
origin = "app"
[[capabilities.grants]]
permission = "notes:read"
allow = ["personal", "private"]
[[capabilities]]
windows = ["main"]
platforms = ["windows"]
origin = "app"
[[capabilities.grants]]
permission = "notes:read"
deny = ["private"]
'''
    )
    peer = Peer("main", "windows", "app")
    assert authority.allows(peer, "notes:read", "personal")
    assert authority.allows(peer, "notes:read", "private") is False


def test_scalar_scope_is_rejected():
    with pytest.raises(ValueError, match="allow"):
        Authority.parse(
            b'''[[capabilities]]
windows = ["main"]
platforms = ["windows"]
origin = "app"
[[capabilities.grants]]
permission = "notes:read"
allow = "personal"
'''
        )
