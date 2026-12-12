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


def _icon(root: Path, icons: dict, platform: str, suffix: str) -> Path | None:
    if platform not in icons:
        return None
    key = f"app.icon.{platform}"
    path = _relative(root, icons[platform], key)
    if path.suffix.lower() != suffix or not path.is_file():
        raise ValueError(f"{key} must point to an existing {suffix} file")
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
    package_id: str = "serpens-app"
    version: str = "0.1.0"
    verify: str | None = None
    title: str | None = None
    windows_icon: Path | None = None
    linux_icon: Path | None = None
    minimize_to_tray: bool = False

    def window_title(self, label: str) -> str:
        return self.title or f"Serpens · {label}"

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
        package_id = app.get("id", "serpens-app")
        version = app.get("version", "0.1.0")
        verify = app.get("verify")
        if not isinstance(package_id, str) or not re.fullmatch(r"[a-z][a-z0-9-]+", package_id):
            raise ValueError("app.id must contain lowercase letters, digits or hyphens")
        if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
            raise ValueError("app.version must be numeric major.minor.patch")
        if verify is not None and (not isinstance(verify, str) or _entry.fullmatch(verify) is None):
            raise ValueError("app.verify must be module:function")
        title = app.get("title")
        if title is not None and (
            not isinstance(title, str) or not title.strip() or any(ord(char) < 32 for char in title)
        ):
            raise ValueError("app.title must be a non-empty single-line string")
        icons = app.get("icon", {})
        if not isinstance(icons, dict) or icons.keys() - {"windows", "linux"}:
            raise ValueError("app.icon must be a table with windows or linux paths")
        minimize_to_tray = app.get("minimize_to_tray", False)
        if not isinstance(minimize_to_tray, bool):
            raise ValueError("app.minimize_to_tray must be a boolean")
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
            entry, tuple(configured), tuple(process_commands), package_id, version, verify,
            title=title, windows_icon=_icon(root, icons, "windows", ".ico"),
            linux_icon=_icon(root, icons, "linux", ".png"),
            minimize_to_tray=minimize_to_tray,
        )
