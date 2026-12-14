"""Verify WebKit requests on the actual session bus without requiring a dock."""

import json
import os
import sys

import pytest

from serpens.__main__ import _host, load_app
from serpens.config import ProjectConfig
from serpens.plugins import prepare_plugins
from serpens.scaffold import create_project


@pytest.mark.skipif(sys.platform != "linux" or os.getenv("SERPENS_TEST_UNIX_DESKTOP") != "1",
                    reason="Requires the GTK desktop acceptance environment")
@pytest.mark.parametrize("mode", [os.environ["IPC_MODE"]] if os.getenv("IPC_MODE") else ["brownfield", "isolation"])
def test_launcher_hints(mode, tmp_path):
    project = create_project(tmp_path / "dock-smoke", template="vanilla", desktop_only=False,
                             framework_wheel=None, npm_cli=None) / "src-serpens"
    with (project / "capabilities.toml").open("a", encoding="utf-8") as caps:
        caps.write("""
[[capabilities.grants]]
permission = "serpens:window-manage"
allow = ["set-badge-count", "set-progress-bar", "set-skip-taskbar", "request-attention"]
""")
    config = ProjectConfig.load(project, mode=mode)
    app = load_app(config)
    plan = prepare_plugins(config, app, platform="linux")
    with plan.activate(app) as plugins, _host(config, app, tmp_path / "profile", None, plugins, visible=True) as host:
        main = host.windows["main"]
        bus = host.Gio.bus_get_sync(host.Gio.BusType.SESSION, None)
        updates = []

        def collect(connection, sender, path, interface, member, parameters, *args):
            if sender == bus.get_unique_name():
                updates.append(parameters.unpack())

        def request(operation, data=None):
            args = json.dumps(dict(operation=operation, instance="", value={"data": data}))
            return main.run(f"await window.serpens.invoke('serpens.window.manage', {args}).catch(e => e.message)")

        subscription = bus.signal_subscribe(None, "com.canonical.Unity.LauncherEntry", "Update",
                                            None, None, host.Gio.DBusSignalFlags.NONE, collect)
        try:
            assert request("set-badge-label", "no") == "PERMISSION_DENIED"
            assert request("set-badge-count", 6) is True
            assert request("set-progress-bar", {"state": "normal", "progress": 75}) is True
            assert request("set-progress-bar", {"state": "none", "progress": 0}) is True
            assert request("set-badge-count") is True
            host.wait(lambda: len(updates) >= 4, "launcher D-Bus signals")
            uri = f"application://{config.package_id}.desktop"
            assert updates == [
                (uri, {"count": 6, "count-visible": True}),
                (uri, {"progress": 0.75, "progress-visible": True}),
                (uri, {"progress": 0.0, "progress-visible": False}),
                (uri, {"count": 0, "count-visible": False}),
            ]
            if host.actual_desktop == "x11":
                assert request("set-skip-taskbar", True) is True
                assert request("set-skip-taskbar", False) is True
                assert request("request-attention") is True
        finally:
            bus.signal_unsubscribe(subscription)
