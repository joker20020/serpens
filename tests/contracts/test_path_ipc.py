import sys

import pytest

from serpens import App
from serpens.__main__ import load_app
from serpens.config import ProjectConfig
from serpens.ipc.authority import Peer
from serpens.ipc.protocol import Topic
from serpens.plugins import prepare_plugins


def project(tmp_path, monkeypatch, app):
    (tmp_path / "serpens.toml").write_text('[app]\nid = "path-contract"\nentry = "fixture:create_app"\n')
    (tmp_path / "capabilities.toml").write_text("")
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr("serpens.__main__._import_callable", lambda entry: lambda: app)
    return ProjectConfig.load(tmp_path)


def test_configured_app_has_paths_and_an_ungranted_builtin(tmp_path, monkeypatch):
    app = App()
    config = project(tmp_path, monkeypatch, app)

    assert load_app(config) is app
    assert app.paths.app_data_dir().name == config.package_id
    command = app.commands["serpens.path.resolve"]
    assert command.scope_argument == "directory"
    assert command.handler(directory="app-data") == str(app.paths.app_data_dir())
    with pytest.raises(ValueError):
        command.handler(directory="../downloads")
    assert load_app(config).commands["serpens.path.resolve"] is command

    plan = prepare_plugins(config, app, platform="windows")
    assert not plan.authority.allows(Peer("main", "windows", "app"), command.permission, "app-data")


def test_existing_app_registration_cannot_supply_builtin_path_permission(tmp_path, monkeypatch):
    app = App()
    app.topics["custom.changed"] = Topic("serpens:path-resolve", "directory")
    config = project(tmp_path, monkeypatch, app)

    with pytest.raises(ValueError, match="serpens:path-resolve"):
        load_app(config)


def test_public_registrations_cannot_reuse_the_builtin_permission_after_load(tmp_path, monkeypatch):
    app = App()
    load_app(project(tmp_path, monkeypatch, app))
    permission = "serpens:path-resolve"

    with pytest.raises(ValueError, match=permission):
        app.command("custom.command", permission=permission, scope="directory", params={"directory": str})(str)
    with pytest.raises(ValueError, match=permission):
        app.event("custom.changed", permission=permission, scope="directory")
    with pytest.raises(ValueError, match=permission):
        app.process_command("custom.worker", permission=permission, scope="directory", params={"directory": str},
                            entry="fixture:worker", root=tmp_path)


def test_builtin_represents_an_unavailable_directory_as_null(tmp_path, monkeypatch):
    app = App()
    config = project(tmp_path, monkeypatch, app)
    load_app(config)

    def unavailable(self, directory):
        raise FileNotFoundError(directory)

    monkeypatch.setattr(type(app.paths), "resolve", unavailable)
    assert app.commands["serpens.path.resolve"].handler(directory="desktop") is None
