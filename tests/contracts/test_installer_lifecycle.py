"""Opt-in NSIS lifecycle tests. Uses a unique test ID and a disposable installation."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from uuid import uuid4

import pytest

from serpens.build_windows import build_installer
from serpens.config import ProjectConfig


@pytest.mark.skipif(os.name != "nt" or not os.getenv("SERPENS_MAKENSIS")
                    or os.getenv("SERPENS_TEST_INSTALL") != "1", reason="Opt in to Windows installation")
@pytest.mark.parametrize("scope", ["currentUser", "perMachine"]
                         if os.getenv("SERPENS_TEST_MACHINE_INSTALL") == "1" else ["currentUser"])
@pytest.mark.parametrize("language", ["en-US", "zh-CN"])
def test_silent_installer_lifecycle(tmp_path, scope, language):
    import winreg
    import ctypes

    package = "sp-test-" + uuid4().hex[:12]
    key = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{package}"
    system = scope == "perMachine"
    if system:
        assert ctypes.windll.shell32.IsUserAnAdmin(), "Use an elevated disposable Windows test runner"
    hive = winreg.HKEY_LOCAL_MACHINE if system else winreg.HKEY_CURRENT_USER
    destination = Path(os.environ["ProgramW6432"]) / package if system else tmp_path / "安装 路径"
    assert not destination.exists()
    bundle = tmp_path / "bundle"
    root = bundle / "app"
    root.mkdir(parents=True)
    (root / "serpens.toml").write_text("""
[build.windows.installer]
languages = ["en-US", "zh-CN"]
install_mode = "both"
show_language_selector = true
[build.license]
default = "terms.txt"
localized = { "zh-CN" = "中文.txt" }
require_acceptance = true
""", encoding="utf-8")
    (root / "terms.txt").write_bytes(b"terms")
    (root / "中文.txt").write_bytes("许可".encode())
    runtime = bundle / "runtime"
    runtime.mkdir()

    def build(version, exit_code=0):
        # The only stand-in is the WebView2 preflight process. NSIS owns every install operation.
        stub = tmp_path / "runtime.nsi"
        stub.write_text(f'''Unicode true
RequestExecutionLevel user
SilentInstall silent
OutFile "{runtime / 'python.exe'}"
Section
  SetErrorLevel {exit_code}
SectionEnd
''', encoding="utf-8-sig")
        subprocess.run([os.environ["SERPENS_MAKENSIS"], "/V2", str(stub)], check=True, timeout=30)
        shutil.copyfile(runtime / "python.exe", runtime / "pythonw.exe")
        (bundle / "manifest.json").write_text(json.dumps([version, exit_code]))
        return build_installer(bundle, tmp_path / f"{version}.exe", package, version,
                               settings=ProjectConfig.load(root).build)

    def install(*args, expected=0):
        cmd = subprocess.list2cmdline([str(setup), "/S", *args])
        result = subprocess.run(cmd if system else cmd + f" /D={destination}", timeout=35)
        assert result.returncode == expected, (args, result.returncode)

    def read(name):
        with winreg.OpenKey(hive, key, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as handle:
            return winreg.QueryValueEx(handle, name)[0]

    def uninstall():
        exe = destination / "Uninstall.exe"
        if exe.is_file() and Path(read("InstallLocation")) == destination:
            copy = tmp_path / "remove.exe"
            shutil.copyfile(exe, copy)
            subprocess.run(f'"{copy}" /S _?={destination}', check=True, timeout=35)

    setup = build("1.0.0")
    lang = "/SERPENS-LANG=" + language
    user = "/SERPENS-SCOPE=currentUser"
    machine = "/SERPENS-SCOPE=perMachine"
    license_path = root / ("中文.txt" if language == "zh-CN" else "terms.txt")
    digest = hashlib.sha256(license_path.read_bytes()).hexdigest()
    accept = "/SERPENS-ACCEPT-LICENSE=" + digest
    try:
        install(expected=11)
        install("/SERPENS-LANG=zz", user, expected=10)
        install("/SERPENS-SCOPE=unsupported", expected=11)
        install(user, lang, expected=13)
        install(user, lang, "/SERPENS-ACCEPT-LICENSE=invalid", expected=13)
        if not ctypes.windll.shell32.IsUserAnAdmin():
            install(machine, expected=14)
        with pytest.raises(FileNotFoundError):
            read("BundleDirectory")
        assert not destination.exists()
        install(machine if system else user, lang, accept)
        assert read("InstallerLanguage") == language
        assert read("InstallScope") == scope
        assert read("LicenseSHA256") == digest
        old = read("BundleDirectory")
        assert Path(old).parent == destination / "versions"
        assert Path(old).name.startswith("1.0.0-")
        launcher = destination / f"{package}.exe"
        original = launcher.read_bytes()
        assert original.startswith(b"MZ")
        assert read("LicenseVersion") == "1.0.0"
        install(user if system else machine, expected=12)
        install()
        assert read("BundleDirectory") == old
        license_path.write_bytes(b"changed")
        setup = build("1.1.0")
        install(accept, expected=13)
        assert read("BundleDirectory") == old and read("LicenseSHA256") == digest
        changed = "/SERPENS-ACCEPT-LICENSE=" + hashlib.sha256(b"changed").hexdigest()
        blocker = destination / "Uninstall.previous.exe"
        blocker.write_bytes(b"unrelated file")
        install(changed, expected=3)
        assert blocker.read_bytes() == b"unrelated file"
        assert read("BundleDirectory") == old and read("LicenseSHA256") == digest
        assert list(destination.glob("versions/*")) == [Path(old)]
        assert launcher.read_bytes() == original
        blocker.unlink()
        install(changed)
        assert read("DisplayVersion") == "1.1.0"
        assert read("LicenseVersion") == "1.1.0"
        assert read("InstallerLanguage") == language
        assert not Path(old).exists()
        current = read("BundleDirectory")
        setup = build("1.2.0", exit_code=1)
        install(expected=2)
        assert read("BundleDirectory") == current and read("DisplayVersion") == "1.1.0"
        assert list(destination.glob("versions/*")) == [Path(current)]
        assert launcher.read_bytes() != original
    finally:
        uninstall()
    with pytest.raises(FileNotFoundError):
        read("BundleDirectory")
    assert not destination.exists()
