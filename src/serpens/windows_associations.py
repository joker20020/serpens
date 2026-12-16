"""Reconcile only values owned by this installation. Executed by the bundled Python."""

import ctypes
from dataclasses import asdict
import json
from pathlib import Path
import re
import sys

from serpens.activation import declarations
from serpens.config import ProjectConfig
from serpens.distribution.layout import installation_root
from serpens.notification_identity import identity, scheme as notification_scheme


CLASSES = r"Software\Classes"
REGISTERED = r"Software\RegisteredApplications"
RECEIPT = "SerpensAssociations"
COMMAND = r"shell\open\command"


def _model(config, bundle):
    return json.loads(json.dumps({
        "notification": identity(config),
        "payload": bundle.relative_to(installation_root(bundle)).as_posix(), "name": config.title or config.package_id,
        "files": [asdict(f) for f in config.build.file_associations],
        "protocols": [asdict(p) for p in config.build.protocols],
    }))


def _entries(package, directory, model):
    """Group by command owner. Never set an extension default or touch UserChoice."""
    if not model:
        return {}
    bundle = directory / model["payload"]
    if installation_root(bundle) != directory or bundle.relative_to(directory).as_posix() != model["payload"]:
        raise ValueError("Invalid installation receipt")
    files = [{k: v for k, v in item.items() if v is not None} for item in model["files"]]
    files, protocols = declarations(files, model["protocols"], None)
    notification = model.get("notification")
    if not (files or protocols or notification):
        return {}
    app = "Serpens." + package
    capabilities = rf"Software\Serpens\{package}\Capabilities"
    result = {}

    def handler(key, label, kind, icon=None):
        base = CLASSES + "\\" + key
        # ShellExecuteEx callers need the actual window owner's PID and exit status.
        command = f'"{bundle / "runtime" / "pythonw.exe"}" -I -B "{bundle / "launch.py"}" --serpens-open {kind} "%1"'
        values = {
            (base, ""): label, (base, "SerpensOwner"): str(bundle),
            (base + "\\" + COMMAND, ""): command,
        }
        if kind in ("url", "notification"):
            values[base, "URL Protocol"] = ""
        if icon:
            values[base + r"\DefaultIcon", ""] = f'"{bundle / "app" / icon}",0'
        result[base] = values
        return values

    for item in files:
        prog = f"{app}.{item.id}"
        values = handler(prog, item.name, "file", item.icon)
        if item.mime:
            values[CLASSES + "\\" + prog, "Content Type"] = item.mime
        for ext in item.extensions:
            values[rf"{CLASSES}\.{ext}\OpenWithProgids", prog] = None
            values[capabilities + r"\FileAssociations", "." + ext] = prog
    for item in protocols:
        prog = f"{app}.{item.id}"
        label = "URL:" + model["name"]
        values = handler(prog, label, "url")
        for scheme in item.schemes:
            handler(scheme, label, "url")
            values[capabilities + r"\URLAssociations", scheme] = prog
    if notification:
        identifier = notification["id"]
        icon = Path(notification["icon"])
        if (not re.fullmatch(r"[A-Za-z][\w.-]{0,127}", identifier, re.ASCII)
                or icon.anchor or ".." in icon.parts or icon.suffix.lower() != ".png"):
            raise ValueError("Invalid notification identity")
        scheme = notification_scheme(identifier)
        if CLASSES + "\\" + scheme in result:
            raise ValueError("Reserved notification scheme")
        handler(scheme, "URL:" + model["name"], "notification")
        key = rf"{CLASSES}\AppUserModelId\{identifier}"
        result[key] = {
            (key, "DisplayName"): model["name"],
            (key, "IconUri"): str(bundle / "app" / icon),
            (key, "SerpensOwner"): str(bundle),
        }
    if not (files or protocols):
        return result
    result[capabilities] = {
        (REGISTERED, app): capabilities,
        (capabilities, "ApplicationName"): model["name"],
        (capabilities, "ApplicationDescription"): model["name"],
        (capabilities, "SerpensOwner"): str(bundle),
    }
    return result


class Registry:
    def __init__(self, scope):
        import winreg

        self.reg = winreg
        self.hive = {"currentUser": winreg.HKEY_CURRENT_USER, "perMachine": winreg.HKEY_LOCAL_MACHINE}[scope]
        self.view = winreg.KEY_WOW64_64KEY

    def get(self, path, name):
        try:
            with self.reg.OpenKey(self.hive, path, 0, self.reg.KEY_READ | self.view) as key:
                return self.reg.QueryValueEx(key, name)
        except FileNotFoundError:
            return None

    def exists(self, path):
        roots = [(self.hive, path)]
        if path.startswith(CLASSES + "\\"):
            roots.append((self.reg.HKEY_CLASSES_ROOT, path[len(CLASSES)+1:]))
        for hive, subkey in roots:
            try:
                with self.reg.OpenKey(hive, subkey, 0, self.reg.KEY_READ | self.view):
                    return True
            except FileNotFoundError:
                continue
        return False

    def set(self, path, name, value):
        if value is None:
            with self.reg.OpenKey(self.hive, path, 0, self.reg.KEY_SET_VALUE | self.view) as key:
                self.reg.DeleteValue(key, name)
            return
        with self.reg.CreateKeyEx(self.hive, path, 0, self.reg.KEY_SET_VALUE | self.view) as key:
            data, kind = value
            self.reg.SetValueEx(key, name, 0, kind, data)

    def clean(self, paths):
        for path in sorted(paths, key=len, reverse=True):
            while path.count("\\") >= 2 and path != CLASSES:
                try:
                    with self.reg.OpenKey(self.hive, path, 0, self.reg.KEY_READ | self.view) as key:
                        if any(self.reg.QueryInfoKey(key)[:2]):
                            break
                    self.reg.DeleteKeyEx(self.hive, path, self.view)
                except OSError:
                    break
                path = path.rpartition("\\")[0]


def _typed(value):
    # REG_NONE (OpenWithProgids) and REG_SZ.
    return (None, 0) if value is None else (value, 1)


def reconcile(registry, package, bundle, model):
    registration = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{package}"
    if registry.get(registration, "BundleDirectory") != _typed(str(bundle)):
        raise ValueError("Not the active bundle")
    receipt = registry.get(registration, RECEIPT)
    directory = installation_root(bundle)
    old = _entries(package, directory, json.loads(receipt[0]) if receipt else None)
    new = _entries(package, directory, model)
    managed = {}
    for base, values in old.items():
        command = (base + "\\" + COMMAND, "")
        keys = [(base, "SerpensOwner")]
        if command in values:
            keys.append(command)
        if all(registry.get(*key) == _typed(values[key]) for key in keys):
            managed[base] = values
    # Preflight every conflict before changing anything, including the merged class view.
    for base in new:
        if base not in managed and registry.exists(base):
            raise ValueError("Registration belongs to another application")
    previous = {key: _typed(data) for values in managed.values() for key, data in values.items()}
    desired = {key: _typed(data) for values in new.values() for key, data in values.items()}
    changes = {}
    for key, expected in previous.items():
        if key not in desired and registry.get(*key) == expected:
            changes[key] = (expected, None)
    for key, data in desired.items():
        current = registry.get(*key)
        if current is not None and current != previous.get(key):
            raise ValueError("Registration value has changed ownership")
        if current != data:
            changes[key] = (current, data)
    changes[registration, RECEIPT] = (receipt, _typed(json.dumps(model)) if new else None)
    applied = []
    try:
        for key, (before, after) in changes.items():
            if before == after:
                continue
            if registry.get(*key) != before:
                raise ValueError("Registration changed during installation")
            registry.set(*key, after)
            applied.append(key)
    except Exception:
        for key in reversed(applied):
            before, after = changes[key]
            if registry.get(*key) == after:
                registry.set(*key, before)
        registry.clean({path for path, name in applied if changes[path, name][0] is None})
        raise
    registry.clean({path for path, name in applied if changes[path, name][1] is None})


def main():
    action, scope = sys.argv[1:]
    if action not in ("install", "remove"):
        raise ValueError("Unknown integration operation")
    bundle = Path(sys.executable).resolve().parent.parent
    config = ProjectConfig.load(bundle / "app")
    model = _model(config, bundle) if action == "install" else None
    reconcile(Registry(scope), config.package_id, bundle, model)
    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)  # SHCNE_ASSOCCHANGED


if __name__ == "__main__":
    main()
