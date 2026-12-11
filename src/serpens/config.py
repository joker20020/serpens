"""Load the desktop project configuration without importing application code."""

from dataclasses import dataclass
from pathlib import Path
import re
import tomllib


_name = re.compile(r"[a-zA-Z][a-zA-Z0-9_-]*")
_entry = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*:[A-Za-z_]\w*")


def _relative(root: Path, value: object, key: str) -> Path:
    if not isinstance(value, str) or not value or Path(value).is_absolute():
        raise ValueError(f"{key} must be a project-relative path")
    path = (root / value).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"{key} escapes the project directory")
    return path


@dataclass(frozen=True)
class ProjectConfig:
    root: Path
    mode: str
    windows: tuple[str, ...]
    authority: Path
    isolation_dir: Path
    entry: str | None
    plugins: tuple[tuple[str, str], ...] = ()
    process_commands: tuple[tuple[str, tuple[str, ...]], ...] = ()

    def environment(self) -> Path:
        for directory in (self.root, *self.root.parents):
            if (directory / "pyproject.toml").is_file():
                return directory / ".venv"
        return self.root / ".venv"

    @classmethod
    def load(cls, root: Path, *, mode: str | None = None) -> "ProjectConfig":
        root = root.resolve(strict=True)
        path = root / "serpens.toml"
        data = tomllib.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        app = data.get("app", {})
        security = data.get("security", {})
        ipc = security.get("ipc", {})
        mode = ipc.get("mode", "brownfield") if mode is None else mode
        if mode not in ("brownfield", "isolation"):
            raise ValueError("security.ipc.mode must be brownfield or isolation")
        windows = app.get("windows", ["main", "settings"])
        if (
            not isinstance(windows, list) or not windows
            or any(not isinstance(label, str) or _name.fullmatch(label) is None for label in windows)
            or len(windows) != len(set(windows))
        ):
            raise ValueError("app.windows must list unique window labels")
        entry = app.get("entry")
        if entry is not None and (not isinstance(entry, str) or _entry.fullmatch(entry) is None):
            raise ValueError("app.entry must be module:factory")
        configured = []
        process_commands = []
        for plugin_id, spec in data.get("plugins", {}).items():
            if not _name.fullmatch(plugin_id) or not isinstance(spec, dict):
                raise ValueError(f"Invalid plugin configuration {plugin_id}")
            enabled = spec.get("enabled", False)
            if type(enabled) is not bool:
                raise ValueError(f"plugins.{plugin_id}.enabled must be boolean")
            if enabled:
                name = spec.get("distribution")
                if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", name):
                    raise ValueError(f"plugins.{plugin_id}.distribution must be a Python distribution name")
                configured.append((plugin_id, name))
                commands = spec.get("process_commands", [])
                if (not isinstance(commands, list)
                        or any(not isinstance(command, str) or not command for command in commands)
                        or len(commands) != len(set(commands))):
                    raise ValueError(f"plugins.{plugin_id}.process_commands must list unique command names")
                process_commands.append((plugin_id, tuple(commands)))
        return cls(
            root, mode, tuple(windows),
            _relative(root, security.get("capabilities", "capabilities.toml"), "security.capabilities"),
            _relative(root, ipc.get("isolation_dir", "frame"), "security.ipc.isolation_dir"),
            entry, tuple(configured), tuple(process_commands),
        )
