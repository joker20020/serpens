"""Remove only framework-owned volatile data for one installed identity and OS user."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys

from serpens.config import ProjectConfig
from serpens.notification_identity import scheme, enabled


def _linked(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _child(parent, name):
    if parent is None or not parent.is_dir():
        return None
    path = parent / name
    return path if path.is_dir() and not _linked(path) and path.resolve().parent == parent.resolve() else None


def _active(directory, key):
    from serpens.activation import _lock

    if directory is None:
        return False
    for path in directory.glob(key + "-*.lock"):
        if _linked(path) or not path.is_file():
            return True
        try:
            with path.open("r+b") as stream:
                _lock(stream, True)
                _lock(stream, False)
        except OSError:
            return True
    return False


def clean_data(config, home):
    """Do not recurse through app data. Preserve preferences, cookies, storage, logs and user files."""
    if not home.is_absolute() or _linked(home):
        return []
    base = _child(home, config.package_id)
    if base is None:
        return []
    removed = []
    activation = _child(base, "activation")
    notices = _child(base, "notifications")
    key = hashlib.sha256(config.identifier.encode()).hexdigest()[:32]
    if _active(activation, key):
        return []
    for folder, stem in ((activation, key + r"-(?:[0-9]+|[0-9a-f]{24})"),
                         (notices, re.escape(scheme(config.identifier)))):
        if folder is None:
            continue
        suffix = r"\.sqlite(?:-journal|-wal|-shm)?"
        if folder == activation:
            suffix = rf"(?:{suffix}|\.lock)"
        for file in folder.iterdir():
            if re.fullmatch(stem + suffix, file.name) and not _linked(file) and file.is_file():
                try:
                    file.unlink()
                    removed.append(file)
                except OSError:
                    pass
        try:
            folder.rmdir()
        except OSError:
            pass

    profile = _child(_child(base, "desktop"), "EBWebView")
    default = _child(profile, "Default")
    for parent, names in ((_child(base, "desktop") if sys.platform == "linux" else None, ("cache",)),
                          (profile, ("ShaderCache", "GrShaderCache", "GraphiteDawnCache")),
                          (default, ("Cache", "Code Cache", "GPUCache", "DawnGraphiteCache", "DawnWebGPUCache"))):
        for name in names:
            cache = _child(parent, name)
            if cache is None:
                continue
            try:
                if any(_linked(path) for path in cache.rglob("*")):
                    continue
                shutil.rmtree(cache)
                removed.append(cache)
            except OSError:
                pass
    for path in (default, profile, _child(base, "desktop"), base):
        if path is not None:
            try:
                path.rmdir()
            except OSError:
                pass
    return removed


def uninstall(bundle, scope):
    from serpens.windows_associations import Registry
    config = ProjectConfig.load(bundle / "app")
    metadata = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    registration = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{config.package_id}"
    if (metadata.get("package_id") != config.package_id or
            Registry(scope).get(registration, "BundleDirectory") != (str(bundle), 1)):
        raise ValueError("Installation is no longer active")
    if scope != "currentUser":
        return  # An elevated uninstaller must not sweep other profiles.
    if enabled(config):
        try:
            from winrt.windows.ui.notifications import ToastNotificationManager
            ToastNotificationManager.history.remove_group_with_id("serpens", config.identifier)
        except (ImportError, OSError, AttributeError):
            pass
    if "autostart" in dict(config.plugins):
        from serpens.extensions.launch import remove_autostart
        remove_autostart(config)
    home = Path(os.environ["LOCALAPPDATA"])
    if home.is_absolute() and not _linked(home):
        clean_data(config, home)


def upgrade(bundle, previous):
    if (not previous.is_absolute() or previous.parent != bundle.parent or previous == bundle
            or not re.fullmatch(r"payload-[0-9a-f]{16}", previous.name)
            or not (previous / "manifest.json").is_file() or _linked(previous)):
        return
    from serpens.extensions.launch import migrate_autostart
    migrate_autostart(ProjectConfig.load(bundle / "app"), previous)


if __name__ == "__main__":
    root = Path(sys.executable).resolve().parent.parent
    if sys.argv[1] == "upgrade":
        upgrade(root, Path(sys.argv[2]))
    else:
        uninstall(root, sys.argv[1])
