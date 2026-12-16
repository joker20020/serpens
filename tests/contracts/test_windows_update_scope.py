from contextlib import nullcontext
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest


@pytest.mark.parametrize("scope,legacy", [("currentUser", False), ("currentUser", True),
                                          ("perMachine", False), ("perMachine", True)])
@pytest.mark.parametrize("relative", ["payload-0123456789abcdef", "versions/1.0.0-0123456789abcdef"])
def test_windows_updater_checks_scope_and_uses_interactive_elevation(tmp_path, monkeypatch, scope, legacy, relative):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2] / "plugins/updater/src"))
    from serpens_updater import install

    payload = tmp_path / relative
    config = SimpleNamespace(root=payload / "app", package_id="scope-demo", version="1.0.0")
    registration = {"BundleDirectory": str(payload), "DisplayVersion": config.version}
    if not legacy:
        registration["InstallScope"] = scope
    records = {scope: registration}

    def open_key(hive, key, reserved, access):
        assert key.endswith(config.package_id) and access == 3
        if hive not in records:
            raise FileNotFoundError
        return nullcontext(records[hive])

    def query(record, name):
        if name not in record:
            raise FileNotFoundError
        return record[name], 1

    monkeypatch.setitem(sys.modules, "winreg", SimpleNamespace(
        HKEY_CURRENT_USER="currentUser", HKEY_LOCAL_MACHINE="perMachine",
        KEY_READ=1, KEY_WOW64_64KEY=2, OpenKey=open_key, QueryValueEx=query))
    calls = []
    monkeypatch.setattr(install.subprocess, "Popen", lambda args, **kwargs: calls.append(args))
    package = tmp_path / "installer.exe"

    def rejected():
        with pytest.raises(OSError):
            install.windows_install(config, package)
        assert not calls

    if scope == "perMachine" and legacy:
        rejected()
        return
    install.windows_install(config, package)
    args, = calls
    assert ("/S" in args) == (scope == "currentUser")
    assert f"/SERPENS-SCOPE={scope}" in args
    assert "/SERPENS-FROM=" + relative.replace("/", "\\") in args
    assert not any(arg.startswith("/SERPENS-ACCEPT-LICENSE") for arg in args)
    calls.clear()
    registration["DisplayVersion"] = "1.1.0"
    rejected()
    registration["DisplayVersion"] = config.version
    registration["BundleDirectory"] = str(tmp_path / "other")
    rejected()
    registration["BundleDirectory"] = str(payload)
    other = "perMachine" if scope == "currentUser" else "currentUser"
    records[other] = {**registration, "InstallScope": other}
    rejected()
    records.clear()
    rejected()
