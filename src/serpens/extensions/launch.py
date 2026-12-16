"""Installed application arguments and operating-system entry points."""

import atexit
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from serpens.activation import parse_open
from serpens.distribution.layout import same_installation
from .base import Refused, Service


def parse_arguments(config, argv):
    if ("cli", "serpens-cli") not in config.plugins or not isinstance(argv, list) or not 1 <= len(argv) <= 32:
        raise ValueError("Business arguments require the CLI plugin")
    allowed = config.plugin_options["cli"].get("arguments", [])
    if not isinstance(allowed, list):
        raise ValueError("Expected an argument allowlist")
    names = set()
    for item in argv:
        if not isinstance(item, str):
            raise ValueError("Invalid argument type")
        match = re.fullmatch(r"--([a-z][a-z0-9-]{0,47})=([^\x00-\x1f\x7f\ud800-\udfff]{1,256})", item)
        if not match or match[1] not in allowed or match[1] in names:
            raise ValueError("Unexpected or duplicate argument")
        names.add(match[1])
    payload = json.dumps(argv, ensure_ascii=False)
    if len(json.dumps(payload)) > 16384:
        raise ValueError("Argument batch too large")
    return "arguments", "launch", payload


class CLI(Service):
    def schema(self, scope, ctx):
        return {"arguments": self.options.get("arguments", [])}


class SingleInstance(Service):
    def __init__(self, name, config):
        super().__init__(name, config)
        if not config.activation.single_instance:
            raise ValueError("Enable app.activation.single_instance for singleinstance")

    def status(self, scope, ctx):
        return {"enabled": self.config.activation.single_instance, "target": self.config.activation.window}


class DeepLink(Service):
    def routes(self, scope, ctx):
        return {"schemes": [s for r in self.config.build.protocols if r.id == scope for s in r.schemes]}

    def validate(self, scope, ctx, url):
        if not isinstance(url, str):
            raise Refused("INVALID_ARGUMENT")
        _, route, _ = parse_open(self.config, ["url", url])[0]
        return {"matched": scope == route}


def _launcher(config):
    bundle = config.root.parent
    if not (bundle / "manifest.json").is_file():
        raise Refused("NOT_INSTALLED")
    if sys.platform == "darwin":
        return [str(bundle.parents[1] / "MacOS" / config.package_id)]
    if sys.platform == "win32" and bundle.parent.name == "versions":
        from serpens.distribution.layout import installation_root
        return [str(installation_root(bundle) / (config.package_id + ".exe"))]
    executable = "pythonw.exe" if sys.platform == "win32" else "bin/python3"
    return [str(bundle / "runtime" / executable), "-I", "-B", str(bundle / "launch.py")]


class Process(Service):
    def exit(self, scope, ctx):
        if ctx.app is None:
            raise Refused("NO_HOST")
        ctx.app.quit()
        return {}

    def restart(self, scope, ctx):
        with self._mutex:
            if ctx.app is None or self.closed:
                raise Refused("NO_HOST")
            command = _launcher(self.config)
            if not Path(command[0]).is_file():
                raise Refused("NOT_INSTALLED")
            self.closed = True
            atexit.register(subprocess.Popen, command, cwd=self.config.root.parent)
            ctx.app.quit()
            return {}


def migrate_autostart(config, previous_payload):
    """Repoint an existing, exactly owned current-user startup value on NSIS upgrade."""
    if sys.platform != "win32" or not previous_payload:
        return
    import winreg

    previous = Path(previous_payload)
    active = config.root.parent
    if not same_installation(previous, active):
        return
    name = "Serpens." + config.package_id
    expected = subprocess.list2cmdline([str(previous / "runtime/pythonw.exe"), "-I", "-B", str(previous / "launch.py")])
    if previous.parent.name == "versions":
        expected = subprocess.list2cmdline([str(previous.parents[1] / (config.package_id + ".exe"))])
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run",
                            0, winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as key:
            if winreg.QueryValueEx(key, name) != (expected, winreg.REG_SZ):
                return
            if ("autostart", "serpens-autostart") in config.plugins:
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, subprocess.list2cmdline(_launcher(config)))
            else:
                winreg.DeleteValue(key, name)
    except (FileNotFoundError, Refused):
        pass


def _linux_startup_entry(config):
    # Only conventional system packages have a stable, installed launcher here.
    name = config.package_id
    if config.root.parent != Path("/opt") / name or not (config.root.parent / "manifest.json").is_file():
        raise Refused("NOT_INSTALLED")
    launcher = Path("/usr/bin") / name
    if not launcher.is_file():
        raise Refused("NOT_INSTALLED")
    home = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
    if not home.is_absolute():
        raise Refused("INVALID_PATH")
    directory = home.resolve() / "autostart"
    data = (f"[Desktop Entry]\nType=Application\nName={name}\nTryExec={launcher}\n"
            f"Exec={launcher}\nX-Serpens-Owner={config.root.parent}\n").encode()
    return directory / f"serpens-{name}.desktop", data


def _linux_autostart(config, action):
    path, data = _linux_startup_entry(config)
    if path.is_symlink() or path.parent.is_symlink():
        raise Refused("FOREIGN_ENTRY")
    if path.exists():
        if not path.is_file() or path.stat().st_size != len(data) or path.read_bytes() != data:
            raise Refused("FOREIGN_ENTRY")
        if action == "disable":
            path.unlink()
            return False
        return True
    if action == "enable":
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(data)
        return True
    return False


def _mac_autostart(config, action):
    from Foundation import NSBundle
    from ServiceManagement import SMAppService, SMAppServiceStatusEnabled, SMAppServiceStatusNotRegistered

    app = Path(NSBundle.mainBundle().bundlePath())
    if app.suffix != ".app" or app / "Contents/Resources/serpens/app" != config.root:
        raise Refused("NOT_INSTALLED")
    service = SMAppService.mainAppService()
    registered = service.status() != SMAppServiceStatusNotRegistered
    if (action == "enable" and not registered) or (action == "disable" and registered):
        change = service.registerAndReturnError_ if action == "enable" else service.unregisterAndReturnError_
        success, _ = change(None)
        if not success:
            raise Refused("SYSTEM_DENIED")
    return service.status() == SMAppServiceStatusEnabled


def _autostart(config, action):
    if sys.platform == "linux":
        return _linux_autostart(config, action)
    if sys.platform == "darwin":
        return _mac_autostart(config, action)

    import winreg

    name = "Serpens." + config.package_id
    command = subprocess.list2cmdline(_launcher(config))
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run",
                        0, winreg.KEY_QUERY_VALUE | (winreg.KEY_SET_VALUE if action else 0)) as key:
        try:
            registered = winreg.QueryValueEx(key, name)
        except FileNotFoundError:
            registered = None
        if registered is not None and registered != (command, winreg.REG_SZ):
            raise Refused("FOREIGN_ENTRY")
        if action == "enable" and not registered:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, command)
            return True
        if action == "disable" and registered:
            winreg.DeleteValue(key, name)
            return False
        return bool(registered)


def remove_autostart(config):
    if ("autostart", "serpens-autostart") in config.plugins:
        try:
            _autostart(config, "disable")
        except (FileNotFoundError, ImportError, Refused):
            pass


class AutoStart(Service):
    def status(self, scope, ctx):
        return {"enabled": _autostart(self.config, None)}

    def enable(self, scope, ctx):
        return {"enabled": _autostart(self.config, "enable")}

    def disable(self, scope, ctx):
        return {"enabled": _autostart(self.config, "disable")}
