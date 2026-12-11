import json
import os
from pathlib import Path
import platform
import sys

import pytest


def pytest_addoption(parser):
    group = parser.getgroup("serpens native desktop")
    group.addoption("--ipc-mode", choices=("brownfield", "isolation"), default=None)
    group.addoption("--desktop", choices=("windows", "wayland", "x11"), default=None)
    group.addoption("--acceptance-report", type=Path, default=None)


@pytest.fixture
def native(request):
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
    }
    request.node.acceptance = (output, result, {})
    if desktop != "windows" or sys.platform != "win32":
        result["reason"] = "desktop_unavailable"
        pytest.fail("The selected cell requires its own native desktop host.")
    if sys.getwindowsversion().build < 22000 or platform.machine().upper() not in ("AMD64", "X86_64"):
        pytest.fail("Windows acceptance requires Windows 11 x64.")
    loader = os.getenv("SERPENS_WEBVIEW2_LOADER")
    if not loader or not Path(loader).is_file():
        result["reason"] = "webview2_loader_missing"
        pytest.fail("Set SERPENS_WEBVIEW2_LOADER to the official x64 WebView2Loader.dll.")
    result["actual_desktop"] = "windows"
    return mode, Path(loader), result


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
            result["status"] = "failed" if result.get("engine") else "unverified"
        elif "skipped" in phases.values():
            result["status"] = "not_applicable"
        elif phases.get("call") == "passed" and result.get("engine"):
            result["status"] = "passed"
    if path is not None and report.when == "teardown":
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as output:
            output.write(json.dumps(result, ensure_ascii=False) + "\n")
