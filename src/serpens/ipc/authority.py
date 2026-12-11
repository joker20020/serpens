from dataclasses import dataclass
from pathlib import Path
import tomllib


@dataclass(frozen=True)
class Peer:
    window: str
    platform: str
    origin: str


@dataclass(frozen=True)
class Grant:
    permission: str
    allow: frozenset[str]
    deny: frozenset[str]


@dataclass(frozen=True)
class Capability:
    windows: frozenset[str]
    platforms: frozenset[str]
    origin: str
    grants: tuple[Grant, ...]


def _strings(values: object, field: str) -> frozenset[str]:
    if not isinstance(values, list) or any(not isinstance(item, str) or not item for item in values):
        raise ValueError(f"{field} must contain an array of nonempty strings")
    return frozenset(values)


class Authority:
    """Authorizes exact string scopes, with deny precedence."""

    def __init__(self, capabilities: tuple[Capability, ...]) -> None:
        self.capabilities = capabilities

    @classmethod
    def load(cls, path: Path) -> "Authority":
        return cls.parse(path.read_bytes())

    @classmethod
    def parse(cls, text: bytes) -> "Authority":
        document = tomllib.loads(text.decode("utf-8"))
        capabilities = []
        for item in document.get("capabilities", []):
            grants = tuple(
                Grant(
                    grant["permission"],
                    _strings(grant.get("allow", []), "allow"),
                    _strings(grant.get("deny", []), "deny"),
                )
                for grant in item["grants"]
            )
            capabilities.append(
                Capability(
                    _strings(item["windows"], "windows"),
                    _strings(item["platforms"], "platforms"),
                    item["origin"],
                    grants,
                )
            )
        return cls(tuple(capabilities))

    def allows(self, peer: Peer, permission: str, resource: str) -> bool:
        allowed = False
        for capability in self.capabilities:
            if (
                peer.window not in capability.windows
                or peer.platform not in capability.platforms
                or peer.origin != capability.origin
            ):
                continue
            for grant in capability.grants:
                if grant.permission == permission:
                    if resource in grant.deny:
                        return False
                    allowed |= resource in grant.allow
        return allowed
