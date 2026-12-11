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
    return project, tmp_path / "profile"


def make_host(native, project, profile, app, active):
    from serpens.host.windows import WindowsApp

    mode, loader, _ = native
    return WindowsApp(loader, project, profile, mode, commands=app.commands,
                      topics=app.topics, plugins=active)


def report_host(native, host):
    _, _, report = native
    report.update(engine=host.engine_version, actual_mode=host.mode, trace=host.trace)


def test_wheel_command_and_events_follow_the_same_window_permissions(native, installed_plugin):
    project, profile = installed_plugin
    app = App()
    plan = prepare_plugins(ProjectConfig.load(project), app, platform="windows")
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
    project, profile = installed_plugin
    config = project / "serpens.toml"
    config.write_text(config.read_text(encoding="utf-8").replace("enabled = true", "enabled = false"),
                      encoding="utf-8")
    app = App()
    project_config = ProjectConfig.load(project)
    with pytest.raises(ValueError, match="Unknown permission"):
        prepare_plugins(project_config, app, platform="windows")
    project_config.authority.write_text("capabilities = []\n", encoding="utf-8")
    plan = prepare_plugins(project_config, app, platform="windows")
    assert not plan.entries
    with plan.activate(app) as active:
        host = make_host(native, project, profile, app, active)
        try:
            with host:
                assert host.windows["main"].run("await window.test.read('personal')") == "INVALID_ARGUMENT"
                assert not any(row["stage"] == "handler" for row in host.trace)
        finally:
            report_host(native, host)
