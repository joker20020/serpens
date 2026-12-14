"""Desktop plugins are delivered as individual wheels and labels retain separate grants."""

from importlib import metadata
import json
import os
from pathlib import Path
import subprocess
import sys

from serpens import App, AppPaths
from serpens.activation import Inbox
from serpens.config import ProjectConfig
from serpens.extensions.catalog import CATALOG
from serpens.extensions.launch import parse_arguments
from serpens.plugins import prepare_plugins
from serpens.scaffold import create_project


def test_desktop_plugins(native, tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[2]
    site = tmp_path / "site"
    commands = ["cli", "store", "os", "singleinstance"]
    if os.environ.get("SERPENS_TEST_ALL_DESKTOP_PLUGINS") == "1":
        platform = "windows" if native.desktop == "windows" else "linux"
        commands = [name for name, spec in CATALOG.items() if platform in spec.platforms]
    subprocess.run([sys.executable, root / "plugins/desktop/build.py", "--out-dir", tmp_path, *commands],
                   check=True, timeout=300)
    subprocess.run(["uv", "pip", "install", "--no-index", "--no-deps", "--target", site, *tmp_path.glob("*.whl")],
                   check=True, timeout=60)
    monkeypatch.syspath_prepend(str(site))
    monkeypatch.setattr(AppPaths, "app_data_dir", lambda _: tmp_path / "data")
    project = create_project(tmp_path / "desktop-test", template="vanilla", desktop_only=False,
                             framework_wheel=None, npm_cli=None) / "src-serpens"
    settings = project / "serpens.toml"
    original = settings.read_text(encoding="utf-8").replace('["main"]', '["main", "detail"]')
    for name in commands:
        original += f'\n[plugins.{name}]\nenabled = true\ndistribution = "serpens-{name}"\n'
    settings.write_text(original + """
[plugins.cli.options]
arguments = ["view"]
[app.activation]
restore = false
single_instance = true
""", encoding="utf-8")
    (project / "capabilities.toml").write_text("""
[[capabilities]]
windows = ["main"]
platforms = ["windows", "linux", "macos"]
origin = "app"
[[capabilities.grants]]
permission = "store:set"
allow = ["prefs"]
[[capabilities.grants]]
permission = "store:get"
allow = ["prefs"]
[[capabilities.grants]]
permission = "singleinstance:listen"
allow = ["launch"]
[[capabilities.grants]]
permission = "cli:listen"
allow = ["launch"]
[[capabilities.grants]]
permission = "os:info"
allow = ["arch"]
""")
    config = ProjectConfig.load(project)
    app = App()
    plan = prepare_plugins(config, app, platform="windows" if native.desktop == "windows" else "linux",
                           distributions=metadata.distributions(path=[str(site)]))

    def invoke(page, operation, scope, **params):
        payload = json.dumps({"scope": scope, "params": params})
        return page.run(f"await window.serpens.invoke('{operation}',{payload}).catch(e=>e.message)")

    with Inbox(config.activation) as inbox, plan.activate(app) as plugins:
        host = native.make_host(project, tmp_path / "profile", native.mode,
                                commands=app.commands, topics=app.topics, plugins=plugins)
        with native.running(host):
            main, other = host.windows["main"], host.windows["detail"]
            for name in commands:
                for operation in CATALOG[name].commands.split():
                    assert invoke(other, name + "." + operation, "prefs") == "PERMISSION_DENIED"
            assert not any(entry["stage"] == "handler" for entry in host.trace)
            assert invoke(other, "store.set", "prefs", key="k", value=1) == "PERMISSION_DENIED"
            assert invoke(main, "store.set", "other", key="k", value=1) == "PERMISSION_DENIED"
            assert not (tmp_path / "data").exists()
            assert invoke(main, "store.set", "prefs", key="k", value="Hello")["ok"]
            assert invoke(main, "store.get", "prefs", key="k")["value"]["data"] == "Hello"
            assert invoke(main, "os.info", "arch")["ok"]
            assert invoke(main, "os.info", "version") == "PERMISSION_DENIED"
            assert main.run("""await window.serpens.listen('cli.arguments', {route:'launch'},
                event => { window.argv = JSON.parse(event.value) }).then(()=>true)""")
            assert inbox.enqueue([parse_arguments(config, ["--view=notes"])])
            inbox.last = 0
            inbox.pump(host)
            host.wait(lambda: not inbox.pending(), "CLI arguments acknowledged")
            assert main.evaluate("window.argv") == ["--view=notes"]
            assert main.run("""await window.serpens.listen('singleinstance.activated', {route:'launch'},
                event => { window.receivedFocus = event.kind }).then(()=>true)""")
            assert inbox.enqueue([("focus", "", "")])
            inbox.last = 0
            inbox.pump(host)
            host.wait(lambda: not inbox.pending(), "second launch acknowledged")
            assert main.evaluate("window.receivedFocus") == "focus"
