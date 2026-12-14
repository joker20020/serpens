"""Resolve application and personal directories without creating them."""

import ctypes
from dataclasses import dataclass
from functools import cache
import os
from pathlib import Path
import re
import sys
import tempfile
from uuid import UUID


_ROAMING_APP_DATA = "3eb685db-65f9-4cf6-a03a-e3ef65729f3d"
_KNOWN_FOLDERS = {
    "app-data": _ROAMING_APP_DATA,
    "app-config": _ROAMING_APP_DATA,
    "app-cache": "f1b32785-6fba-4fcf-9d55-7b8e7f157091",
    "desktop": "b4bfcc3a-db2c-424c-b029-7fe99a87c641",
    "documents": "fdd39ad0-238f-46af-adb4-6c85480369c7",
    "downloads": "374de290-123f-4565-9164-39c4925e467b",
    "music": "4bd8d571-6d19-48d3-be97-422220080e43",
    "videos": "18989b1d-99b5-455b-841c-ab7c74e4ddfc",
    "pictures": "33e28130-4e1e-4676-835a-98395c3bc3bb",
    "public": "dfdf76a2-c82a-4d63-906a-5644ac457385",
    "templates": "a63293e8-664e-48db-a079-df759e0509f7",
    "fonts": "fd228cb7-ae11-4ae3-864c-16f3910ab8fe",
}
_XDG_APP_DIRS = {
    "app-data": ("XDG_DATA_HOME", ".local/share"),
    "app-config": ("XDG_CONFIG_HOME", ".config"),
    "app-cache": ("XDG_CACHE_HOME", ".cache"),
}
_XDG_USER_DIRS = {
    "desktop": ("XDG_DESKTOP_DIR", "Desktop"),
    "documents": ("XDG_DOCUMENTS_DIR", "Documents"),
    "downloads": ("XDG_DOWNLOAD_DIR", "Downloads"),
    "music": ("XDG_MUSIC_DIR", "Music"),
    "videos": ("XDG_VIDEOS_DIR", "Videos"),
    "pictures": ("XDG_PICTURES_DIR", "Pictures"),
    "templates": ("XDG_TEMPLATES_DIR", "Templates"),
    "public": ("XDG_PUBLICSHARE_DIR", "Public"),
}
_USER_DIR_SETTING = re.compile(r'\s*(XDG_[A-Z]+_DIR)\s*=\s*"((?:\\.|[^"\\])*)"\s*(?:#.*)?')


@dataclass(frozen=True)
class AppPaths:
    """Find the current user's directories for one application ID."""

    app_id: str
    root: Path | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.app_id, str) or not re.fullmatch(r"[a-z][a-z0-9-]+", self.app_id):
            raise ValueError("app.id must contain lowercase letters, digits or hyphens")

    def resolve(self, directory: str) -> Path:
        if isinstance(directory, str) and directory in _EXTRA:
            return _extra(self, directory)
        if not isinstance(directory, str) or directory not in _KNOWN_FOLDERS:
            raise ValueError(f"Unknown directory: {directory!r}")
        if sys.platform == "win32":
            base = _windows_known_folder(_KNOWN_FOLDERS[directory])
            if directory == "app-cache":
                return base / self.app_id / "cache"
            if directory in _XDG_APP_DIRS:
                return base / self.app_id
            return base
        if sys.platform == "darwin":
            if directory in {"fonts", "templates"}:
                return _home() / "Library" / ("Fonts" if directory == "fonts" else "Templates")
            from Foundation import NSFileManager, NSUserDomainMask
            import Foundation

            kind = {
                "app-data": Foundation.NSApplicationSupportDirectory,
                "app-config": Foundation.NSApplicationSupportDirectory,
                "app-cache": Foundation.NSCachesDirectory,
                "desktop": Foundation.NSDesktopDirectory,
                "documents": Foundation.NSDocumentDirectory,
                "downloads": Foundation.NSDownloadsDirectory,
                "music": Foundation.NSMusicDirectory,
                "videos": Foundation.NSMoviesDirectory,
                "pictures": Foundation.NSPicturesDirectory,
                "public": Foundation.NSSharedPublicDirectory,
            }[directory]
            urls = NSFileManager.defaultManager().URLsForDirectory_inDomains_(kind, NSUserDomainMask)
            if not urls:
                raise FileNotFoundError(directory)
            base = Path(urls[0].path())
            return base / self.app_id if directory in _XDG_APP_DIRS else base
        if sys.platform == "linux":
            if directory == "fonts":
                return _xdg_base(*_XDG_APP_DIRS["app-data"]) / "fonts"
            if directory in _XDG_APP_DIRS:
                return _xdg_base(*_XDG_APP_DIRS[directory]) / self.app_id
            return _xdg_user_dir(directory)
        raise OSError("Application directories are supported on Windows, Linux and macOS")

    def app_local_data_dir(self) -> Path:
        return self.resolve("app-local-data")

    def app_log_dir(self) -> Path:
        return self.resolve("app-log")

    def config_dir(self) -> Path:
        return self.resolve("config")

    def cache_dir(self) -> Path:
        return self.resolve("cache")

    def data_dir(self) -> Path:
        return self.resolve("data")

    def local_data_dir(self) -> Path:
        return self.resolve("local-data")

    def home_dir(self) -> Path:
        return self.resolve("home")

    def executable_dir(self) -> Path:
        return self.resolve("executable")

    def runtime_dir(self) -> Path:
        return self.resolve("runtime")

    def resource_dir(self) -> Path:
        return self.resolve("resources")

    def temp_dir(self) -> Path:
        return self.resolve("temp")

    def template_dir(self) -> Path:
        return self.resolve("templates")

    def picture_dir(self) -> Path:
        return self.resolve("pictures")

    def font_dir(self) -> Path:
        return self.resolve("fonts")

    def public_dir(self) -> Path:
        return self.resolve("public")

    def app_data_dir(self) -> Path:
        return self.resolve("app-data")

    def app_config_dir(self) -> Path:
        return self.resolve("app-config")

    def app_cache_dir(self) -> Path:
        return self.resolve("app-cache")

    def desktop_dir(self) -> Path:
        return self.resolve("desktop")

    def document_dir(self) -> Path:
        return self.resolve("documents")

    def download_dir(self) -> Path:
        return self.resolve("downloads")

    def audio_dir(self) -> Path:
        return self.resolve("music")

    def video_dir(self) -> Path:
        return self.resolve("videos")


_EXTRA = {"app-local-data", "app-log", "cache", "data", "local-data", "config", "home", "runtime",
          "temp", "resources", "executable"}


def _extra(paths, name):
    if name == "home":
        return _home()
    if name == "temp":
        return Path(tempfile.gettempdir())
    if name == "resources":
        if paths.root is None:
            raise FileNotFoundError("Resource path requires a project")
        return paths.root / "resources"
    if name == "executable":
        return Path(sys.executable).resolve().parent
    if name == "app-local-data":
        return paths.resolve("local-data") / paths.app_id
    if name == "app-log":
        if sys.platform == "darwin":
            return _home() / "Library/Logs" / paths.app_id
        return paths.app_local_data_dir() / "logs"
    if name == "runtime":
        if sys.platform == "linux":
            value = Path(os.environ.get("XDG_RUNTIME_DIR", ""))
            if not value.is_absolute():
                raise FileNotFoundError(name)
            return value
        return paths.temp_dir()
    if sys.platform == "win32":
        return _windows_known_folder(_KNOWN_FOLDERS["app-cache" if name in {"local-data", "cache"} else "app-data"])
    if sys.platform == "darwin":
        return _home() / "Library" / {"cache": "Caches", "config": "Preferences"}.get(name, "Application Support")
    return _xdg_base(*_XDG_APP_DIRS["app-" + name.removeprefix("local-")])


def _home() -> Path:
    home = Path.home()
    if not home.is_absolute():
        raise FileNotFoundError("The user's home directory must be absolute")
    return home


def _xdg_base(variable: str, default: str) -> Path:
    configured = Path(os.environ.get(variable, ""))
    return configured if configured.is_absolute() else _home() / default


def _xdg_user_dir(directory: str) -> Path:
    key, default = _XDG_USER_DIRS[directory]
    home = _home()
    settings = _xdg_base(*_XDG_APP_DIRS["app-config"]) / "user-dirs.dirs"
    try:
        text = settings.read_text(encoding="utf-8-sig")
    except (FileNotFoundError, NotADirectoryError, IsADirectoryError, UnicodeDecodeError):
        return home / default

    chosen = None
    for line in text.split("\n"):
        match = _USER_DIR_SETTING.fullmatch(line)
        if match is None or match[1] != key:
            continue
        raw = match[2]
        if "\0" in raw:
            continue
        value = re.sub(r'\\(["\\$`])', r"\1", raw)
        if raw == "$HOME" or raw.startswith("$HOME/"):
            value = str(home) + value[len("$HOME"):]
        candidate = Path(value)
        if candidate.is_absolute():
            chosen = candidate

    if chosen is None:
        return home / default
    if os.path.normpath(chosen) == os.path.normpath(home):
        raise FileNotFoundError(f"The {directory} directory is disabled")
    return chosen


@cache
def _windows_bindings():
    from ctypes import wintypes
    from .host.win32 import HRESULT, P, PTR, api, co_uninitialize, free

    get_folder = api(ctypes.WinDLL("shell32"), "SHGetKnownFolderPath", HRESULT, P, wintypes.DWORD, P, PTR(P))
    # WinDLL exposes the raw HRESULT so an existing MTA can be preserved.
    initialize = api(ctypes.WinDLL("ole32"), "CoInitializeEx", HRESULT, P, wintypes.DWORD)
    return get_folder, initialize, co_uninitialize, free


def _windows_known_folder(identifier: str) -> Path:
    get_folder, initialize, uninitialize, free = _windows_bindings()
    guid = (ctypes.c_byte * 16).from_buffer_copy(UUID(identifier).bytes_le)
    com_status = initialize(None, 2)  # COINIT_APARTMENTTHREADED
    if com_status < 0 and com_status & 0xffffffff != 0x80010106:  # RPC_E_CHANGED_MODE
        raise OSError(f"Could not initialize COM (HRESULT 0x{com_status & 0xffffffff:08X})")
    address = ctypes.c_void_p()
    try:
        status = get_folder(ctypes.byref(guid), 0x4000, None, ctypes.byref(address))  # KF_FLAG_DONT_VERIFY
        if status < 0:
            hresult = status & 0xffffffff
            # HRESULT_FROM_WIN32(ERROR_FILE_NOT_FOUND / ERROR_PATH_NOT_FOUND)
            error = FileNotFoundError if hresult in (0x80070002, 0x80070003) else OSError
            raise error(f"Could not read Windows Known Folder {identifier} (HRESULT 0x{hresult:08X})")
        if not address:
            raise FileNotFoundError(f"Windows Known Folder {identifier} has no path")
        location = Path(ctypes.wstring_at(address))
        if not location.is_absolute():
            raise OSError(f"Windows Known Folder {identifier} returned a nonabsolute path")
        return location
    finally:
        try:
            if address:
                free(address)
        finally:
            if com_status >= 0:
                uninitialize()
