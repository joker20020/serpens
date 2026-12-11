from contextlib import contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path
import platform
import subprocess
import sys

import pytest


def pytest_addoption(parser):
    group = parser.getgroup("serpens native desktop")
    group.addoption("--ipc-mode", choices=("brownfield", "isolation"), default=None)
    group.addoption("--desktop", choices=("windows", "wayland", "x11"), default=None)
    group.addoption("--acceptance-report", type=Path, default=None)


@dataclass
class NativeCell:
    desktop: str
    mode: str
    report: dict
    loader: Path | None = None

    @property
    def platform(self):
        return "windows" if self.desktop == "windows" else "linux"

    def make_host(self, project, profile, mode, **options):
        if self.desktop == "windows":
            from serpens.host.windows import WindowsApp

            return WindowsApp(self.loader, project, profile, mode, **options)
        from serpens.host.linux import LinuxApp

        return LinuxApp(project, profile, mode, **options)

    @contextmanager
    def running(self, host):
        try:
            with host:
                actual = host.actual_desktop if self.platform == "linux" else "windows"
                if actual != self.desktop:
                    self.report["reason"] = "desktop_mismatch"
                    pytest.fail(f"GTK opened {actual!r} instead of the requested {self.desktop!r} backend.")
                assert host.engine_version, "Native host did not report a web engine version."
                assert host.mode == self.mode, "Native host did not start in the requested IPC mode."
                yield host
        finally:
            actual = host.actual_desktop if self.platform == "linux" else "windows"
            self.report.update(
                actual_desktop=actual, actual_mode=host.mode, engine=host.engine_version, trace=host.trace,
            )


@pytest.fixture(scope="session")
def source_revision():
    revision = os.getenv("GITHUB_SHA")
    if revision:
        return revision
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=Path(__file__).parents[2],
            capture_output=True, check=True, text=True, timeout=5,
        )
        return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


@pytest.fixture
def native(request, source_revision):
    mode = request.config.getoption("--ipc-mode")
    desktop = request.config.getoption("--desktop")
    output = request.config.getoption("--acceptance-report")
    if mode is None and desktop is None:
        pytest.skip("Select a native acceptance cell using --desktop and --ipc-mode.")
    if not mode or not desktop:
        pytest.fail("Select both --desktop and --ipc-mode.")
    result = {
        "test": request.node.name, "requested_desktop": desktop, "requested_mode": mode,
        "os": sys.platform, "os_version": platform.version(), "machine": platform.machine(),
        "python": sys.version.split()[0], "status": "unverified",
        "source_revision": source_revision,
    }
    request.node.acceptance = (output, result, {})
    required_platform = "win32" if desktop == "windows" else "linux"
    if sys.platform != required_platform:
        result["reason"] = "desktop_unavailable"
        pytest.fail("The selected cell requires its own native desktop host.")
    if desktop != "windows":
        release = platform.freedesktop_os_release()
        result.update(distribution=release.get("ID"), distribution_version=release.get("VERSION_ID"))
        if (result["distribution"], result["distribution_version"], result["machine"]) != (
            "ubuntu", "24.04", "x86_64",
        ):
            result["reason"] = "unsupported_os"
            pytest.fail("Linux acceptance requires Ubuntu 24.04 x86_64.")
        return NativeCell(desktop, mode, result)
    if sys.getwindowsversion().build < 22000 or platform.machine().upper() not in ("AMD64", "X86_64"):
        result["reason"] = "unsupported_os"
        pytest.fail("Windows acceptance requires Windows 11 x64.")
    loader = os.getenv("SERPENS_WEBVIEW2_LOADER")
    if not loader or not Path(loader).is_file():
        result["reason"] = "webview2_loader_missing"
        pytest.fail("Set SERPENS_WEBVIEW2_LOADER to the official x64 WebView2Loader.dll.")
    result["actual_desktop"] = "windows"
    return NativeCell(desktop, mode, result, Path(loader))


@pytest.fixture
def native_windows(native):
    if native.desktop != "windows":
        pytest.skip("This case exercises Win32 or WebView2 internals.")
    return native


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    entry = getattr(item, "acceptance", None)
    if not entry:
        return
    path, result, phases = entry
    phases[report.when] = report.outcome
    if report.failed:
        if call.excinfo:
            result["failure_type"] = call.excinfo.typename
    if report.when == "teardown":
        if "failed" in phases.values():
            if result.get("engine") and result.get("actual_desktop") == result["requested_desktop"]:
                result["status"] = "failed"
        elif "skipped" in phases.values():
            result["status"] = "not_applicable"
        elif phases.get("call") == "passed" and result.get("engine"):
            result["status"] = "passed"
    if path is not None and report.when == "teardown":
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as output:
            output.write(json.dumps(result, ensure_ascii=False) + "\n")
