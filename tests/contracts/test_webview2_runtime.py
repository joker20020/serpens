from contextlib import nullcontext
from io import BytesIO
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest


def test_existing_runtime_skips_the_bootstrapper(monkeypatch):
    from serpens.host import webview2_runtime as runtime

    probe = Mock(return_value="145.0.0.0")
    download = Mock()
    monkeypatch.setattr(runtime, "probe_runtime", probe)
    monkeypatch.setattr(runtime, "_download_bootstrapper", download)

    assert runtime.ensure_runtime(Path("loader.dll")) == "145.0.0.0"
    probe.assert_called_once_with(Path("loader.dll"))
    download.assert_not_called()


def test_only_missing_runtime_triggers_download(monkeypatch):
    from serpens.host import webview2_runtime as runtime

    probe = Mock(side_effect=OSError("WebView2 loader could not be opened"))
    download = Mock()
    monkeypatch.setattr(runtime, "probe_runtime", probe)
    monkeypatch.setattr(runtime, "_download_bootstrapper", download)

    with pytest.raises(OSError, match="loader could not be opened"):
        runtime.ensure_runtime(Path("loader.dll"))
    download.assert_not_called()


@pytest.mark.parametrize("signature_valid", [True, False])
def test_missing_runtime_bootstraps_only_after_verification(monkeypatch, signature_valid):
    from serpens.host import webview2_runtime as runtime

    options = runtime.WebView2Settings(request_timeout_seconds=17)
    actions = []
    downloaded = []
    loader = Path("loader.dll")

    def probe(path):
        assert path == loader
        actions.append("probe")
        if actions == ["probe"]:
            raise runtime.WebView2RuntimeMissing("missing")
        return "145.0.0.0"

    def download(path, settings):
        assert settings.request_timeout_seconds == 17
        actions.append("download")
        downloaded.append(path)
        path.write_bytes(b"bootstrapper")

    def verify(path, settings):
        assert settings.request_timeout_seconds == 17
        actions.append("verify")
        assert path.read_bytes() == b"bootstrapper"
        if not signature_valid:
            raise OSError("invalid Authenticode signature")

    def install(path, settings):
        assert settings.request_timeout_seconds == 17
        actions.append("install")
        assert path == downloaded[0]

    monkeypatch.setattr(runtime, "probe_runtime", probe)
    monkeypatch.setattr(runtime, "_download_bootstrapper", download)
    monkeypatch.setattr(runtime, "_verify_microsoft_signature", verify)
    monkeypatch.setattr(runtime, "_run_bootstrapper", install)

    if signature_valid:
        assert runtime.ensure_runtime(loader, options) == "145.0.0.0"
        assert actions == ["probe", "download", "verify", "install", "probe"]
    else:
        with pytest.raises(OSError, match="invalid Authenticode signature"):
            runtime.ensure_runtime(loader, options)
        assert actions == ["probe", "download", "verify"]
    assert not downloaded[0].parent.exists()


def test_successful_bootstrapper_still_requires_runtime(monkeypatch):
    from serpens.host import webview2_runtime as runtime

    probe = Mock(side_effect=runtime.WebView2RuntimeMissing("missing"))
    monkeypatch.setattr(runtime, "probe_runtime", probe)
    for action in ("_download_bootstrapper", "_verify_microsoft_signature", "_run_bootstrapper"):
        monkeypatch.setattr(runtime, action, Mock())

    with pytest.raises(OSError, match="still unavailable"):
        runtime.ensure_runtime(Path("loader.dll"))
    assert probe.call_count == 2


def test_bootstrapper_is_silent_and_has_a_timeout(monkeypatch, tmp_path):
    from serpens.host import webview2_runtime as runtime

    run = Mock(return_value=SimpleNamespace(returncode=1))
    monkeypatch.setattr(runtime.subprocess, "run", run)
    executable = tmp_path / "MicrosoftEdgeWebview2Setup.exe"

    with pytest.raises(OSError, match="status 1"):
        runtime._run_bootstrapper(executable)
    assert run.call_args.args[0] == [str(executable), "/silent", "/install"]
    assert run.call_args.kwargs["timeout"] > 0


def test_download_size_is_bounded(monkeypatch, tmp_path):
    from serpens.host import webview2_runtime as runtime

    opener = SimpleNamespace(open=Mock(return_value=BytesIO(b"oversized")))
    monkeypatch.setattr(runtime, "build_opener", lambda handler: opener)
    monkeypatch.setattr(runtime, "DOWNLOAD_LIMIT", 2)

    with pytest.raises(OSError, match="size limit"):
        runtime._download_bootstrapper(tmp_path / "setup.exe")
    opener.open.assert_called_once_with(runtime.BOOTSTRAPPER_URL, timeout=10)


@pytest.mark.skipif(sys.platform != "win32", reason="loads the Windows native bindings")
@pytest.mark.parametrize(("status", "missing"), [(0, True), (-2147024894, True), (-2147024891, False)])
def test_null_version_or_file_not_found_indicates_missing_runtime(monkeypatch, status, missing):
    from serpens.host import webview2_runtime as runtime, win32

    monkeypatch.setattr(win32.c, "WinDLL", lambda loader: object())
    monkeypatch.setattr(win32, "api", lambda *args: lambda *args: status)

    with pytest.raises(OSError) as error:
        runtime.probe_runtime(Path("loader.dll"))
    assert isinstance(error.value, runtime.WebView2RuntimeMissing) == missing


@pytest.mark.skipif(sys.platform != "win32", reason="loads the Windows native bindings")
@pytest.mark.parametrize(("channel", "registered"), [("beta", False), ("Dev", False), ("canary", True)])
def test_preview_selection_requires_evergreen_registration(monkeypatch, channel, registered):
    from serpens.host import webview2_runtime as runtime, win32

    preview = f"146.0.0.0 {channel}"
    loader = Path("loader.dll")
    query = Mock(return_value=preview)
    evergreen = Mock(side_effect=[registered, True])
    download = Mock()
    verify = Mock()
    install = Mock()
    monkeypatch.setattr(win32, "webview2_version", query)
    monkeypatch.setattr(runtime, "_evergreen_registered", evergreen, raising=False)
    monkeypatch.setattr(runtime, "_download_bootstrapper", download)
    monkeypatch.setattr(runtime, "_verify_microsoft_signature", verify)
    monkeypatch.setattr(runtime, "_run_bootstrapper", install)

    assert runtime.ensure_runtime(loader) == preview
    expected_calls = 1 if registered else 2
    assert query.call_args_list == [call(loader)] * expected_calls
    assert evergreen.call_count == expected_calls
    assert download.call_count == verify.call_count == install.call_count == int(not registered)


@pytest.mark.skipif(sys.platform != "win32", reason="loads the Windows registry bindings")
@pytest.mark.parametrize(("machine", "user", "expected"), [
    ("146.0.0.0", None, True),
    ("0.0.0.0", "146.0.0.0", True),
    (None, "0.0.0.0", False),
    ("", "invalid-version", False),
])
def test_evergreen_registration_reads_the_documented_registry_views(monkeypatch, machine, user, expected):
    import winreg
    from serpens.host import webview2_runtime as runtime

    values = {winreg.HKEY_LOCAL_MACHINE: machine, winreg.HKEY_CURRENT_USER: user}

    def query(key, name):
        assert name == "pv"
        if values[key] is None:
            raise FileNotFoundError
        return values[key], winreg.REG_SZ

    open_key = Mock(side_effect=lambda root, *args: nullcontext(root))
    monkeypatch.setattr(winreg, "OpenKey", open_key)
    monkeypatch.setattr(winreg, "QueryValueEx", query)
    assert runtime._evergreen_registered() == expected
    path = r"Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    calls = [call(winreg.HKEY_LOCAL_MACHINE, path, 0, winreg.KEY_READ | winreg.KEY_WOW64_32KEY)]
    if machine != "146.0.0.0":
        calls.append(call(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_READ))
    assert open_key.call_args_list == calls


@pytest.mark.parametrize(("action", "platform", "expected"), [
    ("dev", "windows", ["ensure", "launch"]),
    ("dev", "linux", ["launch"]),
    ("doctor", "windows", ["doctor"]),
    ("build", "windows", ["build"]),
])
def test_cli_limits_runtime_installation_to_windows_dev(monkeypatch, tmp_path, action, platform, expected):
    from serpens import __main__ as cli, bundle
    from serpens.host import webview2_runtime as runtime

    monkeypatch.setattr(cli.sys, "argv", ["serpens", action, "--project", str(tmp_path)])
    monkeypatch.setattr(cli.sys, "prefix", str(tmp_path))
    config = SimpleNamespace(root=tmp_path, environment=lambda: tmp_path, build=cli.ProjectConfig.build,
                             webview2=cli.ProjectConfig.webview2)
    monkeypatch.setattr(cli.ProjectConfig, "load", lambda *args, **kwargs: config)
    monkeypatch.setattr(cli, "_target", lambda: platform)
    monkeypatch.setattr(cli, "_loader", lambda: Path("loader.dll") if platform == "windows" else None)
    monkeypatch.setattr(cli, "load_app", lambda config: object())
    monkeypatch.setattr(cli, "prepare_plugins", lambda *args, **kwargs: object())
    monkeypatch.setattr(bundle, "check_site", lambda path: None)
    calls = []
    monkeypatch.setattr(runtime, "ensure_runtime", lambda loader, settings: calls.append("ensure"))
    monkeypatch.setattr(cli, "_launch", lambda *args, **kwargs: calls.append("launch"))
    monkeypatch.setattr(cli, "_diagnose", lambda *args: calls.append("doctor") or {})
    monkeypatch.setattr(bundle, "build", lambda *args: calls.append("build"))

    assert cli.main() == 0
    assert calls == expected


@pytest.mark.parametrize(("option", "platform", "called", "exit_code"), [
    ("--check-runtime", "win32", "probe", 0),
    ("--ensure-runtime", "win32", "ensure", 0),
    ("--check-runtime", "linux", None, 1),
    ("--ensure-runtime", "linux", None, 1),
])
def test_installed_runtime_commands(monkeypatch, tmp_path, option, platform, called, exit_code):
    from serpens import __main__ as cli
    from serpens.host import webview2_runtime as runtime

    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "serpens.toml").write_text("[webview2]\ninstall_timeout_seconds = 180\n")
    monkeypatch.setattr(cli.sys, "argv", ["launch.py", option])
    monkeypatch.setattr(cli.sys, "platform", platform)
    probe = Mock(return_value="145.0.0.0")
    ensure = Mock(return_value="145.0.0.0")
    monkeypatch.setattr(runtime, "probe_runtime", probe)
    monkeypatch.setattr(runtime, "ensure_runtime", ensure)
    assert cli.installed_main(tmp_path) == exit_code
    loader = tmp_path / "tools" / "WebView2Loader.dll"
    for name, function in (("probe", probe), ("ensure", ensure)):
        if called == name:
            settings = runtime.WebView2Settings(install_timeout_seconds=180)
            args = (loader, settings) if name == "ensure" else (loader,)
            function.assert_called_once_with(*args)
        else:
            function.assert_not_called()
