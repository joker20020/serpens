from importlib import metadata
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from serpens import App
from serpens.config import ProjectConfig
from serpens.plugins import prepare_plugins
from test_bridge import EXAMPLE


PLUGIN = EXAMPLE.parent / "plugins" / "notes"


@pytest.fixture(scope="session")
def wheel_site(tmp_path_factory):
    folder = tmp_path_factory.mktemp("notes-wheel")
    wheels = folder / "wheels"
    site = folder / "site"
    environment = dict(os.environ, UV_LINK_MODE="copy")
    subprocess.run(["uv", "build", "--wheel", "--out-dir", str(wheels), str(PLUGIN)],
                   env=environment, check=True, timeout=60)
    (wheel,) = wheels.glob("*.whl")
    subprocess.run(["uv", "pip", "install", "--no-index", "--no-deps", "--target", str(site), str(wheel)],
                   env=environment, check=True, timeout=30)
    return site


@pytest.fixture
def installed_plugin(native, request, tmp_path, monkeypatch):
    wheel_site = request.getfixturevalue("wheel_site")
    monkeypatch.syspath_prepend(str(wheel_site))
    project = shutil.copytree(EXAMPLE, tmp_path / "example")
    return project, tmp_path / "profile", wheel_site


def wheel_plan(project, app, site):
    return prepare_plugins(ProjectConfig.load(project), app, platform="windows",
                           distributions=metadata.distributions(path=[str(site)]))


def make_host(native, project, profile, app, active):
    from serpens.host.windows import WindowsApp

    mode, loader, _ = native
    return WindowsApp(loader, project, profile, mode, commands=app.commands,
                      topics=app.topics, plugins=active)


def report_host(native, host):
    _, _, report = native
    report.update(engine=host.engine_version, actual_mode=host.mode, trace=host.trace)


def test_wheel_command_and_events_follow_the_same_window_permissions(native, installed_plugin):
    project, profile, site = installed_plugin
    app = App()
    plan = wheel_plan(project, app, site)
    with plan.activate(app) as active:
        host = make_host(native, project, profile, app, active)
        try:
            with host:
                main, settings = host.windows["main"], host.windows["settings"]
                assert main.run("await window.test.read('personal')") == {"title": "Plan", "body": "Friday"}
                assert main.run("await window.test.read('private', '43')") == "PERMISSION_DENIED"
                assert main.run("await window.test.read('personal', '43')") == "NOT_FOUND"
                assert settings.run("await window.test.read('personal')") == "PERMISSION_DENIED"
                assert settings.run("await window.test.subscribe('personal')") == "PERMISSION_DENIED"
                assert main.run("await window.test.subscribe('personal')") is True
                assert host.emit("notes.changed", {"collection": "personal"}) == 1
                assert main.run("await window.test.nextEvent()") == {"collection": "personal"}
                assert sum(row["stage"] == "handler" for row in host.trace) == 2
        finally:
            report_host(native, host)
    assert not app.commands and not app.topics


def test_installed_but_disabled_plugin_has_no_bridge_commands(native, installed_plugin):
    project, profile, site = installed_plugin
    config = project / "serpens.toml"
    config.write_text(config.read_text(encoding="utf-8").replace("enabled = true", "enabled = false"),
                      encoding="utf-8")
    app = App()
    project_config = ProjectConfig.load(project)
    with pytest.raises(ValueError, match="Unknown permission"):
        wheel_plan(project, app, site)
    project_config.authority.write_text("capabilities = []\n", encoding="utf-8")
    plan = wheel_plan(project, app, site)
    assert not plan.entries
    with plan.activate(app) as active:
        host = make_host(native, project, profile, app, active)
        try:
            with host:
                assert host.windows["main"].run("await window.test.read('personal')") == "INVALID_ARGUMENT"
                assert not any(row["stage"] == "handler" for row in host.trace)
        finally:
            report_host(native, host)


def test_wheel_read_can_use_process_with_the_same_command_and_permissions(native, installed_plugin):
    import sys

    project, profile, site = installed_plugin
    config = project / "serpens.toml"
    with config.open("a", encoding="utf-8") as stream:
        stream.write('process_commands = ["notes.read"]\n')
    app = App()
    plan = wheel_plan(project, app, site)
    assert plan.entries[0].commands["notes.read"].worker is not None
    with plan.activate(app) as active:
        host = make_host(native, project, profile, app, active)
        try:
            with host:
                main, settings = host.windows["main"], host.windows["settings"]
                assert settings.run("await window.test.read('personal')") == "PERMISSION_DENIED"
                assert main.run("await window.test.read('private', '43')") == "PERMISSION_DENIED"
                assert not any(row["stage"] == "worker_spawn" for row in host.trace)
                assert main.run("await window.test.read('personal')") == {"title": "Plan", "body": "Friday"}
                assert host.runtime.workers.active_pids() == ()
                assert "serpens_notes.worker" not in sys.modules
        finally:
            report_host(native, host)


def test_worker_crash_recovery_cancel_and_exit_cleanup(native, installed_plugin):
    import ctypes as c
    from ctypes import wintypes as w

    from serpens.host.win32 import api
    project, profile, site = installed_plugin
    config_path = project / "serpens.toml"
    config_path.write_text(config_path.read_text(encoding="utf-8").replace("enabled = true", "enabled = false"),
                           encoding="utf-8")
    path = project / "lifecycle_handler.py"
    path.write_text('''
import os
import time
def read(*, collection, id):
    if id == "crash":
        os._exit(31)
    if id == "long":
        time.sleep(30)
    return {"title": "Recovered", "body": str(os.getpid())}
''', encoding="utf-8")
    app = App()
    app.process_command("notes.read", permission="notes:read", scope="collection",
                        params={"collection": str, "id": str}, entry="lifecycle_handler:read", root=project)
    app.event("notes.changed", permission="notes:observe", scope="collection")
    kernel = c.WinDLL("kernel32", use_last_error=True)
    open_process = api(kernel, "OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
    wait_process = api(kernel, "WaitForSingleObject", w.DWORD, w.HANDLE, w.DWORD)
    close_handle = api(kernel, "CloseHandle", w.BOOL, w.HANDLE)
    process_handle = None
    plan = wheel_plan(project, app, site)
    with plan.activate(app) as active:
        host = make_host(native, project, profile, app, active)
        try:
            with host:
                main = host.windows["main"]
                assert main.run("await window.test.read('personal', 'crash')") == "WORKER_EXITED"
                assert host.windows["settings"].run("await window.test.read('personal')") == "PERMISSION_DENIED"
                recovered = main.run("await window.test.read('personal')")
                assert recovered["title"] == "Recovered"
                spawned = [row for row in host.trace if row["stage"] == "worker_spawn"]
                assert len(spawned) == 2 and spawned[0]["task"] != spawned[1]["task"]
                assert int(recovered["body"]) == spawned[1]["pid"]
                first = spawned[0]
                assert sum(
                    row["stage"] == "queued_for_page" and row["id"] == first["id"]
                    and row["session"] == first["session"]
                    for row in host.trace
                ) == 1

                main.evaluate("""
                    window.abortWorker = new AbortController();
                    window.workerPromise = window.test.read('personal', 'long', {signal: abortWorker.signal});
                    null
                """)
                host.wait(lambda: len(host.runtime.workers.active_pids()) == 1, "running worker")
                assert main.run("(abortWorker.abort(), await window.workerPromise)") == "CANCELLED"
                host.wait(lambda: not host.runtime.workers.active_pids(), "worker cancellation cleanup")

                main.evaluate("window.test.read('personal', 'long'); null")
                host.wait(lambda: len(host.runtime.workers.active_pids()) == 1, "worker active at shutdown")
                pid, = host.runtime.workers.active_pids()
                process_handle = open_process(0x00100000, False, pid)  # SYNCHRONIZE
                assert process_handle
            assert not host.runtime.workers.active_pids()
            assert wait_process(process_handle, 0) == 0
            spawned = [row["task"] for row in host.trace if row["stage"] == "worker_spawn"]
            exited = [row["task"] for row in host.trace if row["stage"] == "worker_exit"]
            assert len(spawned) == 4 and set(spawned) == set(exited)
        finally:
            if process_handle:
                close_handle(process_handle)
            report_host(native, host)
