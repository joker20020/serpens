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
    def load(cls, path: Path, **constraints) -> "Authority":
        try:
            return cls.parse(path.read_bytes(), **constraints)
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"{path}: invalid capabilities: {error}") from error

    @classmethod
    def parse(
        cls, text: bytes, *, permissions: set[str] | None = None, windows: set[str] | None = None,
        permission_sets: dict[str, list[str]] | None = None,
    ) -> "Authority":
        document = tomllib.loads(text.decode("utf-8"))
        local = document.get("permission_sets", {})
        if local.keys() & (permission_sets or {}).keys():
            raise ValueError("Application permission groups collide with plugin groups")
        groups = {**(permission_sets or {}), **local}
        expanded: dict[str, frozenset[str]] = {}

        def expand(name: str, visiting: frozenset[str] = frozenset()) -> frozenset[str]:
            if name in visiting:
                raise ValueError(f"Permission group cycle involving {name}")
            if name not in groups:
                if permissions is not None and name not in permissions:
                    raise ValueError(f"Unknown permission {name}")
                return frozenset({name})
            if name not in expanded:
                members = _strings(groups[name], name)
                expanded[name] = frozenset().union(*(expand(member, visiting | {name}) for member in members))
            return expanded[name]

        for group in groups:
            if permissions is not None and group in permissions:
                raise ValueError(f"Permission group duplicates {group}")
            expand(group)
        capabilities = []
        for item in document.get("capabilities", []):
            labels = _strings(item["windows"], "windows")
            platforms = _strings(item["platforms"], "platforms")
            if platforms - {"windows", "linux", "macos"}:
                raise ValueError("Capability platforms must use windows, linux or macos")
            if windows is not None and labels - windows:
                raise ValueError(f"Unknown window labels: {', '.join(sorted(labels - windows))}")
            grants = tuple(
                Grant(
                    name,
                    _strings(grant.get("allow", []), "allow"),
                    _strings(grant.get("deny", []), "deny"),
                )
                for grant in item["grants"]
                for name in sorted(expand(grant["permission"]))
            )
            capabilities.append(
                Capability(
                    labels,
                    platforms,
                    item["origin"],
                    grants,
                )
            )
        return cls(tuple(capabilities))

    def describe(self, peer: Peer) -> dict[str, dict[str, list[str]]]:
        """Return the effective exact scopes without executing application code."""
        allowed: dict[str, set[str]] = {}
        denied: dict[str, set[str]] = {}
        for capability in self.capabilities:
            if (
                peer.window in capability.windows and peer.platform in capability.platforms
                and peer.origin == capability.origin
            ):
                for grant in capability.grants:
                    allowed.setdefault(grant.permission, set()).update(grant.allow)
                    denied.setdefault(grant.permission, set()).update(grant.deny)
        return {
            name: {"allow": sorted(values - denied[name]), "deny": sorted(denied[name])}
            for name, values in sorted(allowed.items())
        }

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
