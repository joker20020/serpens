"""Exercise actual native parenting, isolated child permissions and close propagation."""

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
def test_native_child_view(mode, tmp_path):
    project = create_project(tmp_path / "child-smoke", template="vanilla", desktop_only=False,
                             framework_wheel=None, npm_cli=None) / "src-serpens"
    settings = project / "serpens.toml"
    settings.write_text(settings.read_text().replace(
        'windows = ["main"]', 'windows = ["main", "extra", "pane"]\ndeferred_windows = ["pane"]'))
    with (project / "capabilities.toml").open("a", encoding="utf-8") as caps:
        caps.write("""
[[capabilities.grants]]
permission = "serpens:window-manage"
allow = ["webview:pane", "set-size:pane", "set-position:pane", "outer-position:pane", "hide:pane", "show:pane"]
[[capabilities]]
windows = ["extra"]
origin = "app"
platforms = ["linux", "macos"]
[[capabilities.grants]]
permission = "serpens:window-manage"
allow = ["reparent:pane"]
""")
    config = ProjectConfig.load(project, mode=mode)
    app = load_app(config)
    mac = sys.platform == "darwin"
    plan = prepare_plugins(config, app, platform="macos" if mac else "linux")
    with plan.activate(app) as plugins, _host(config, app, tmp_path / "profile", None, plugins, visible=True) as host:
        main, extra = host.windows["main"], host.windows["extra"]

        def manage(sender, operation, instance="", data=None):
            args = json.dumps(dict(operation=operation + ":pane", instance=instance, value={"data": data}))
            return sender.run(f'await window.serpens.invoke("serpens.window.manage",{args}).catch(e=>e.message)')

        info = manage(main, "webview")
        assert info["embedded"] and info["parent"] == "main"
        identity = info["instance"]
        pane = host.windows["pane"]
        host.wait(lambda: pane.ready, "native child document")
        session = pane.session.id
        assert manage(pane, "hide", identity) == "PERMISSION_DENIED"
        assert manage(main, "hide", identity) is True
        assert manage(main, "set-size", identity, {"width": 160, "height": 120}) is True
        assert manage(main, "set-position", identity, {"x": 16, "y": 32}) is True
        assert manage(main, "outer-position", identity) == {"x": 16, "y": 32}
        assert manage(main, "show", identity) is True
        assert manage(extra, "reparent", identity) is True
        assert pane.session.id == session
        if mac:
            assert pane.view.superview() == extra.view
        else:
            assert pane.root_box.get_parent() == extra.stack
        extra.close()
        assert pane.closed and "pane" not in host.windows
        assert manage(main, "show", identity) == {"error": "STALE_WINDOW"}
