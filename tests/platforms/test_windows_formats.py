"""Opt-in deployment on Windows with a unique, disposable current-user identity."""

import json
import os
from pathlib import Path
import shutil
import subprocess
from uuid import uuid4
from zipfile import ZipFile

import pytest

from serpens.__main__ import _loader
from serpens.bundle import build
from serpens.config import ProjectConfig
from serpens.plugins import prepare_plugins
from serpens.scaffold import create_project
from serpens.testing import _project


@pytest.mark.skipif(os.name != "nt" or os.getenv("SERPENS_TEST_WINDOWS_FORMATS") != "1",
                    reason="Requires an interactive Windows desktop, NSIS, WiX and Windows SDK")
@pytest.mark.parametrize("format", ["msi", "installer", "msix"])
def test_current_user_deployment(format, monkeypatch, tmp_path):
    import winreg

    name = "sp-check-" + uuid4().hex[:10]
    project = create_project(tmp_path / name, template="vanilla", desktop_only=False,
                             framework_wheel=None, npm_cli=None) / "src-serpens"
    monkeypatch.delenv("SERPENS_SIGN_THUMBPRINT", raising=False)
    monkeypatch.delenv("SERPENS_MSIX_IDENTITY", raising=False)
    monkeypatch.setenv("SERPENS_MSIX_PUBLISHER", "CN=LocalTest")
    config = ProjectConfig.load(project, mode="isolation")
    assert config.package_id == name
    with _project(config) as app:
        plan = prepare_plugins(config, app, platform="windows")
        package = build(config, plan, tmp_path / "out", format, _loader())
    if format == "msix":
        with ZipFile(package) as archive:
            assert name.encode() in archive.read("AppxManifest.xml")
            assert "runtime/Lib/site-packages/serpens/distribution/msix.py" in archive.namelist()
            assert "Assets/44x44.png" in archive.namelist()
        return

    def execute(*args):
        subprocess.run(args, timeout=300, check=True)

    msi = format == "msi"
    key = (r"Software\Serpens" if msi else
           r"Software\Microsoft\Windows\CurrentVersion\Uninstall") + "\\" + name

    def installed():
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
            return Path(winreg.QueryValueEx(handle, "BundleDirectory")[0])

    home = Path(os.environ["LOCALAPPDATA"])
    destination = home / "Programs" / name if msi else tmp_path / "installed"
    data = home / name
    link = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs" / (name + ".lnk")
    assert not any(path.exists() for path in (destination, data, link))
    with pytest.raises(FileNotFoundError):
        installed()

    if msi:
        execute("msiexec.exe", "/i", package, "/qn", "/norestart")
    else:
        execute(package, "/S", f"/D={destination}")
    cache = data / "desktop/EBWebView/Default/Cache/test.tmp"
    keep = data / "settings.txt"
    try:
        bundle = installed()
        assert bundle == destination if msi else bundle.parent == destination / "versions"
        assert link.is_file()
        cache.parent.mkdir(parents=True)
        cache.write_bytes(b"cache")
        keep.write_bytes(b"keep")
        report = tmp_path / "report.json"
        execute(bundle / "runtime/python.exe", "-I", "-B", bundle / "launch.py",
                "--verify", "--profile", tmp_path / "webview", "--report", report)
        checks = json.loads(report.read_bytes())["checks"]
        assert checks["rendered"] and checks["denied"] == "PERMISSION_DENIED"
    finally:
        if msi:
            execute("msiexec.exe", "/x", package, "/qn", "/norestart")
        elif installed().parent == destination / "versions":
            copy = tmp_path / "uninstall-test.exe"
            shutil.copyfile(destination / "Uninstall.exe", copy)
            execute(copy, "/S", f"_?={destination}")
    assert not any(path.exists() for path in (link, cache, destination))
    with pytest.raises(FileNotFoundError):
        installed()
    assert keep.read_bytes() == b"keep"
    keep.unlink()
    data.rmdir()
