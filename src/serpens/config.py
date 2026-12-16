"""Load the desktop project configuration without importing application code."""

from dataclasses import dataclass, field, fields
from pathlib import Path
import sys
import re
import tomllib

from serpens.activation import ActivationOptions, FileType, Protocol, declarations
from serpens.installer import License, WindowsInstaller
from serpens.origins import DEFAULT_ORIGINS, WebOrigins


DEFAULT_APP_VERSION = "0.1.0"
DEFAULT_WIDTH = 640
DEFAULT_HEIGHT = 480
DEFAULT_STARTUP_TIMEOUT_MS = 12000


def _positive_int(table, key, default, section="app", maximum=2_147_483_647):
    value = table.get(key, default)
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(f"{section}.{key} must be an integer from 1 to {maximum}")
    return value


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
class RuntimeSettings:
    workers: int = 4
    capacity: int = 32
    ui_queue_capacity: int = 64
    ui_batch_size: int = 64
    ui_idle_ms: int = 5
    tray_registration_timeout_ms: int = 1500
    trace_limit: int = 1024
    max_pending_commands: int = 8
    max_subscriptions: int = 32
    max_pending_events: int = 16
    max_resources: int = 64
    max_page_size: int = 256
    linux_outbox_capacity: int = 64
    worker_exit_timeout_ms: int = 3000
    worker_shutdown_timeout_ms: int = 5000
    async_shutdown_timeout_ms: int = 2000
    request_timeout_ms: int = 5000
    startup_notice_ms: int = 10000

    @classmethod
    def load(cls, table):
        return _integer_settings(cls, table, "runtime")


@dataclass(frozen=True)
class WebView2Settings:
    request_timeout_seconds: int = 10
    download_timeout_seconds: int = 45
    signature_timeout_seconds: int = 30
    install_timeout_seconds: int = 300

    @classmethod
    def load(cls, table):
        return _integer_settings(cls, table, "webview2")


def _integer_settings(cls, table, section):
    if not isinstance(table, dict) or table.keys() - {item.name for item in fields(cls)}:
        raise ValueError(f"Invalid {section} setting")
    return cls(**{item.name: _positive_int(table, item.name, item.default, section)
                  for item in fields(cls)})


@dataclass(frozen=True)
class PythonBuild:
    mode: str = "cython"
    include_dev: bool = False
    include_dependency_tests: bool = False

    @classmethod
    def load(cls, values):
        if not isinstance(values, dict) or values.keys() - {item.name for item in fields(cls)}:
            raise ValueError("Invalid build.python setting")
        settings = cls(**values)
        if settings.mode not in ("cython", "source"):
            raise ValueError("build.python.mode must be cython or source")
        for key in ("include_dev", "include_dependency_tests"):
            if not isinstance(getattr(settings, key), bool):
                raise ValueError(f"build.python.{key} must be a boolean")
        return settings


@dataclass(frozen=True)
class BuildSettings:
    frontend_dist: str = "dist"
    output_dir: str = ".artifacts/dist"
    nsis_timeout_seconds: int = 180
    update_exit_timeout_ms: int = 60000
    maintainer: str = "Serpens"
    description: str | None = None
    category: str = "Utility"
    installer: WindowsInstaller = field(default_factory=WindowsInstaller)
    license: License | None = None
    file_associations: tuple[FileType, ...] = ()
    protocols: tuple[Protocol, ...] = ()
    localized_names: dict[str, str] = field(default_factory=dict, hash=False)
    before_build: tuple[str, ...] = ()
    after_build: tuple[str, ...] = ()
    resources: tuple[str, ...] = ()
    external_bins: tuple[str, ...] = ()
    python: PythonBuild = field(default_factory=PythonBuild)
    exclude: tuple[str, ...] = ()

    @classmethod
    def load(cls, table, root=None):
        if (not isinstance(table, dict) or "installer" in table
                or table.keys() - {item.name for item in fields(cls)} - {"windows"}):
            raise ValueError("Invalid build setting")
        table = dict(table)
        table["python"] = PythonBuild.load(table.get("python", {}))
        table["file_associations"], table["protocols"] = declarations(
            table.get("file_associations", []), table.get("protocols", []), root)
        names = table.get("localized_names", {})
        if not isinstance(names, dict) or any(
            not re.fullmatch(r"[a-z]{2,3}(?:-[A-Z]{2})?", tag) or not isinstance(value, str)
            or not value.strip() or any(ord(c) < 32 for c in value) for tag, value in names.items()
        ):
            raise ValueError("Invalid build.localized_names")
        for key in ("before_build", "after_build", "resources", "external_bins", "exclude"):
            if key not in table:
                continue
            values = table[key]
            if not isinstance(values, list) or not all(isinstance(v, str) and v and "\0" not in v for v in values):
                raise ValueError(f"build.{key} requires an array of strings")
            if key in ("resources", "external_bins", "exclude"):
                for value in values:
                    if Path(value).anchor or ".." in Path(value).parts or not Path(value).parts:
                        raise ValueError(f"Invalid build.{key} path")
            table[key] = tuple(values)
        windows = table.pop("windows", {})
        if not isinstance(windows, dict) or windows.keys() - {"installer"}:
            raise ValueError("Invalid build.windows setting")
        table["installer"] = WindowsInstaller.load(windows.get("installer", {}))
        if "license" in table:
            table["license"] = License.load(table["license"], root)
        for key in ("frontend_dist", "output_dir"):
            value = table.get(key, getattr(cls, key))
            if (not isinstance(value, str) or not value.strip() or Path(value).anchor
                    or not Path(value).parts or ".." in Path(value).parts):
                raise ValueError(f"build.{key} must name a relative subdirectory")
        for key in ("maintainer", "description", "category"):
            if key in table:
                value = table[key]
                if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 for c in value):
                    raise ValueError(f"build.{key} must be a non-empty single line")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*", table.get("category", cls.category)):
            raise ValueError("build.category must be a desktop category identifier")
        _positive_int(table, "nsis_timeout_seconds", cls.nsis_timeout_seconds, "build")
        _positive_int(table, "update_exit_timeout_ms", cls.update_exit_timeout_ms, "build")
        return cls(**table)


@dataclass(frozen=True)
class TraySettings:
    open_label: str = "Open"
    exit_label: str = "Exit"
    menu_label: str = "Menu"
    menu_window: str | None = None
    menu_width: int = 260
    menu_height: int = 160

    @classmethod
    def load(cls, table):
        if not isinstance(table, dict) or table.keys() - {item.name for item in fields(cls)}:
            raise ValueError("Invalid app.tray setting")
        for name, value in table.items():
            if name in {"menu_width", "menu_height"}:
                _positive_int(table, name, getattr(cls, name), "app.tray", maximum=32767)
                continue
            if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 for c in value):
                raise ValueError("app.tray labels must be nonempty single lines")
        return cls(**table)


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
    version: str = DEFAULT_APP_VERSION
    verify: str | None = None
    title: str | None = None
    windows_icon: Path | None = None
    linux_icon: Path | None = None
    minimize_to_tray: bool = False
    decorations: bool = True
    tray: TraySettings = TraySettings()
    width: int = DEFAULT_WIDTH
    height: int = DEFAULT_HEIGHT
    startup_timeout_ms: int = DEFAULT_STARTUP_TIMEOUT_MS
    origins: WebOrigins = DEFAULT_ORIGINS
    runtime: RuntimeSettings = RuntimeSettings()
    build: BuildSettings = BuildSettings()
    webview2: WebView2Settings = WebView2Settings()
    platform_identifier: str | None = None
    activation: ActivationOptions = ActivationOptions()
    deferred_windows: tuple[str, ...] = ()
    plugin_options: dict[str, dict] = field(default_factory=dict, hash=False)

    @property
    def identifier(self) -> str:
        return self.platform_identifier or self.package_id

    def installation(self, format: str) -> dict[str, str]:
        scope = {"installer": self.build.installer.install_mode, "deb": "perMachine", "bundle": "portable",
                 "msi": "perMachine" if self.build.installer.install_mode == "perMachine" else "currentUser",
                 "msix": "currentUser", "app": "portable", "dmg": "portable",
                 "pkg": "perMachine", "mas": "perMachine", "appimage": "portable", "rpm": "perMachine",
                 "flatpak": "managed", "snap": "perMachine", "aur": "perMachine"}[format]
        return {"identifier": self.identifier, "format": format, "scope": scope}

    def frontend_settings(self) -> dict[str, str]:
        # Keep staged assets portable. The host renders these aliases for its engine at load time.
        origin = ("https" if sys.platform == "win32" else "serpens") + "://" + self.origins.app_host
        return {"appOrigin": origin, "mode": self.mode, "frontendDist": self.build.frontend_dist,
                "outputDir": self.build.output_dir, "sdkOrigin": DEFAULT_ORIGINS.sdk,
                "isolationOrigin": DEFAULT_ORIGINS.isolation}

    def render_asset(self, data: bytes, origins: WebOrigins) -> bytes:
        data = origins.render(data)
        for key in ("request_timeout_ms", "startup_notice_ms"):
            tag = f"/* serpens:{key} */ ".encode()
            data = data.replace(tag + str(getattr(RuntimeSettings, key)).encode(),
                                tag + str(getattr(self.runtime, key)).encode())
        return data

    @property
    def needs_rendering(self) -> bool:
        return (self.origins != DEFAULT_ORIGINS
                or self.runtime.request_timeout_ms != RuntimeSettings.request_timeout_ms
                or self.runtime.startup_notice_ms != RuntimeSettings.startup_notice_ms)

    def window_geometry(self, label):
        if label == self.tray.menu_window:
            return self.tray.menu_width, self.tray.menu_height, False
        return self.width, self.height, self.decorations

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
        if not isinstance(app, dict) or not isinstance(security, dict):
            raise ValueError("app and security must be TOML tables")
        ipc = security.get("ipc", {})
        if not isinstance(ipc, dict):
            raise ValueError("security.ipc must be a TOML table")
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
        package_id = app.get("id", cls.package_id)
        version = app.get("version", cls.version)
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
        tray = TraySettings.load(app.get("tray", {}))
        if tray.menu_window is not None and (not minimize_to_tray or tray.menu_window not in windows[1:]):
            raise ValueError("app.tray.menu_window requires minimize_to_tray and a secondary window")
        deferred = app.get("deferred_windows", [])
        if (not isinstance(deferred, list) or any(x not in windows[1:] or x == tray.menu_window for x in deferred)
                or len(set(deferred)) != len(deferred)):
            raise ValueError("app.deferred_windows must list unique secondary non-tray window labels")
        decorations = app.get("decorations", True)
        if not isinstance(decorations, bool):
            raise ValueError("app.decorations must be a boolean")
        identifier = app.get("identifier")
        if identifier is not None and (not isinstance(identifier, str) or len(identifier) > 128 or
                                       not all(_name.fullmatch(part) for part in identifier.split("."))):
            raise ValueError("app.identifier requires dot-separated identifiers up to 128 characters")
        configured = []
        options = {}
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
                options[plugin_id] = spec.get("options", {})
                if not isinstance(options[plugin_id], dict):
                    raise ValueError(f"plugins.{plugin_id}.options must be a table")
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
            minimize_to_tray=minimize_to_tray, decorations=decorations,
            tray=tray, deferred_windows=tuple(deferred),
            activation=ActivationOptions.load(app.get("activation", {}), windows),
            platform_identifier=identifier, plugin_options=options,
            width=_positive_int(app, "width", DEFAULT_WIDTH, maximum=32767),
            height=_positive_int(app, "height", DEFAULT_HEIGHT, maximum=32767),
            startup_timeout_ms=_positive_int(app, "startup_timeout_ms", DEFAULT_STARTUP_TIMEOUT_MS),
            origins=WebOrigins.load(security.get("origins", {})),
            runtime=RuntimeSettings.load(data.get("runtime", {})),
            build=BuildSettings.load(data.get("build", {}), root),
            webview2=WebView2Settings.load(data.get("webview2", {})),
        )
