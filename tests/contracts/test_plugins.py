from importlib import metadata
import sys

import pytest

from serpens import App
from serpens.config import ProjectConfig
from serpens.plugins import prepare_plugins


def install_metadata(directory, name, *, requires=(), setup="", api=1):
    module = f"fixture_{name}"
    package = directory / module
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "plugin.py").write_text(
        f"""from pathlib import Path
trace = Path({str(directory / 'plugin.trace')!r})
def record(value):
    with trace.open("a", encoding="utf-8") as stream:
        stream.write(value + "\\n")
record("import {name}")
class Plugin:
    def setup(self, ctx):
        record("setup {name}")
        ctx.on_close(lambda: record("close {name}"))
        {setup or 'pass'}
def create_plugin():
    return Plugin()
""", encoding="utf-8"
    )
    (package / "serpens-plugin.toml").write_text(
        f'id = "{name}"\nplugin_api = {api}\ncommand_api = 1\n'
        f'platforms = ["windows"]\nrequires_plugins = {list(requires)!r}\n', encoding="utf-8"
    )
    dist_info = directory / f"fixture_{name}-1.0.dist-info"
    dist_info.mkdir()
    (dist_info / "METADATA").write_text(
        f"Name: fixture-{name}\nVersion: 1.0\n", encoding="utf-8"
    )
    (dist_info / "entry_points.txt").write_text(
        f"[serpens.plugins]\n{name} = {module}.plugin:create_plugin\n", encoding="utf-8"
    )
    (dist_info / "RECORD").write_text(
        "".join(f"{module}/{file},,\n" for file in ("__init__.py", "plugin.py", "serpens-plugin.toml")),
        encoding="utf-8"
    )
    return module


@pytest.fixture
def plugins(tmp_path, monkeypatch):
    installed = tmp_path / "installed"
    installed.mkdir()
    monkeypatch.syspath_prepend(str(installed))
    project = tmp_path / "project"
    project.mkdir()
    (project / "capabilities.toml").write_text("capabilities = []\n", encoding="utf-8")
    yield installed, project
    for name in tuple(sys.modules):
        if name.startswith("fixture_"):
            sys.modules.pop(name)


def project_config(project, **entries):
    (project / "serpens.toml").write_text("".join(
        f'[plugins.{name}]\ndistribution = "fixture-{name}"\nenabled = {str(enabled).lower()}\n'
        for name, enabled in entries.items()
    ), encoding="utf-8")
    return ProjectConfig.load(project)


def prepare(installed, config, app):
    return prepare_plugins(config, app, platform="windows",
                           distributions=metadata.distributions(path=[str(installed)]))


def test_discovery_is_static_and_activation_follows_dependencies(plugins):
    installed, project = plugins
    install_metadata(installed, "first", requires=("second",))
    install_metadata(installed, "second")
    install_metadata(installed, "disabled", api=99)
    config = project_config(project, first=True, disabled=False, second=True)
    app = App()
    trace = installed / "plugin.trace"
    plan = prepare(installed, config, app)
    assert [entry.id for entry in plan.entries] == ["second", "first"]
    assert not trace.exists()
    with plan.activate(app):
        assert trace.read_text().splitlines() == ["import second", "setup second", "import first", "setup first"]
    assert trace.read_text().splitlines()[-2:] == ["close first", "close second"]
    assert "fixture_disabled.plugin" not in sys.modules


def test_python_service_and_options_only_live_during_activation(plugins):
    installed, project = plugins
    install_metadata(installed, "first", setup='ctx.provide(ctx.options["service"])')
    project_config(project, first=True)
    with (project / "serpens.toml").open("a") as stream:
        stream.write('[plugins.first.options]\nservice = "test"\n')
    app = App()
    plan = prepare(installed, ProjectConfig.load(project), app)
    with plan.activate(app):
        assert app.plugin("first") == "test"
    with pytest.raises(KeyError):
        app.plugin("first")


def test_failed_setup_rolls_back_current_and_previous_plugin(plugins):
    installed, project = plugins
    install_metadata(installed, "ok")
    install_metadata(installed, "bad", requires=("ok",), setup='raise ValueError("setup failed")')
    app = App()
    plan = prepare(installed, project_config(project, ok=True, bad=True), app)
    with pytest.raises(ValueError, match="setup failed"):
        with plan.activate(app):
            pytest.fail("Setup failure published a registry")
    assert not app.commands
    assert (installed / "plugin.trace").read_text().splitlines()[-2:] == ["close bad", "close ok"]


@pytest.mark.parametrize("problem", ["cycle", "unknown_permission", "wrong_api"])
def test_invalid_plan_rejected_before_import(plugins, problem):
    installed, project = plugins
    install_metadata(installed, "a", requires=("b",) if problem == "cycle" else (),
                     api=2 if problem == "wrong_api" else 1)
    install_metadata(installed, "b", requires=("a",) if problem == "cycle" else ())
    config = project_config(project, a=True, b=True)
    if problem == "unknown_permission":
        config.authority.write_text('''
[[capabilities]]
windows = ["main"]
platforms = ["windows"]
origin = "app"
[[capabilities.grants]]
permission = "a:unknown"
allow = ["personal"]
''', encoding="utf-8")
    with pytest.raises(ValueError, match="cycle|Unknown permission|API"):
        prepare(installed, config, App())
    assert not (installed / "plugin.trace").exists()
