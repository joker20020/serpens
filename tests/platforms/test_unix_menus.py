"""Run with the native GTK or AppKit desktop acceptance jobs."""

import json
import os
import sys

import pytest

from serpens.__main__ import _host, load_app
from serpens.config import ProjectConfig
from serpens.plugins import prepare_plugins
from serpens.scaffold import create_project


@pytest.mark.skipif(sys.platform not in {"darwin", "linux"} or os.getenv("SERPENS_TEST_UNIX_DESKTOP") != "1",
                    reason="Requires the native Unix desktop acceptance environment")
@pytest.mark.parametrize("mode", [os.environ["IPC_MODE"]] if os.getenv("IPC_MODE") else ["brownfield", "isolation"])
def test_native_webkit_menu_and_tray(mode, tmp_path):
    project = create_project(tmp_path / "menu-smoke", template="vanilla", desktop_only=False,
                             framework_wheel=None, npm_cli=None) / "src-serpens"
    with (project / "capabilities.toml").open("a", encoding="utf-8") as capabilities:
        capabilities.write("""
[[capabilities.grants]]
permission = "serpens:menu"
allow = ["install-app", "remove-app", "help-menu"]
[[capabilities.grants]]
permission = "serpens:tray"
allow = ["create", "update", "get", "remove"]
[[capabilities.grants]]
permission = "serpens:app-control"
allow = ["profiles", "clear-profile"]
""")
    config = ProjectConfig.load(project, mode=mode)
    app = load_app(config)
    mac = sys.platform == "darwin"
    plan = prepare_plugins(config, app, platform="macos" if mac else "linux")
    with plan.activate(app) as plugins, _host(config, app, tmp_path / "profile", None, plugins, visible=True) as host:
        window = host.windows["main"]

        def send(channel, action, **value):
            args = json.dumps(dict(action=action, value=value))
            return window.run(f"await window.serpens.invoke('serpens.{channel}.control', {args})")

        items = [{"id": "view", "text": "Tools", "items": [
            {"id": "preview", "text": "Preview", "checked": True, "accelerator": "Ctrl+P"},
            {"id": "line", "separator": True}, {"id": "off", "text": "Info", "enabled": False}]}]
        assert send("menu", "install-app", items=items)
        bar = window.menus.bar
        if mac:
            assert bar.submenus["view"].numberOfItems() == 3
            assert send("menu", "help-menu", id="view")
        else:
            assert bar.bar.get_parent() == window.root_box
            assert bar.model.get_n_items() == 1
        assert send("menu", "remove-app")
        assert window.menus.bar is None
        profiles = send("app", "profiles")
        assert len(profiles) == 1
        assert send("app", "clear-profile", id=profiles[0])
        assert send("tray", "create", id="status", visible=mac, items=items)
        assert send("tray", "update", id="status", title="Ready")
        assert send("tray", "get", id="status")["title"] == "Ready"
        if mac:
            assert window.menus.icons["status"].native.button().title() == "Ready"
        assert send("tray", "remove", id="status")
        assert not window.menus.icons
