import sys

import pytest

from serpens.__main__ import _host, load_app
from serpens.config import ProjectConfig
from serpens.plugins import prepare_plugins
from serpens.scaffold import create_project

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="requires native AppKit and WebKit")


@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
@pytest.mark.parametrize("custom", [False, True], ids=["native-menu", "webview-menu"])
def test_mac_host(mode, custom, tmp_path):
    desktop = create_project(tmp_path / "mac-smoke", template="vanilla", desktop_only=False,
                             framework_wheel=None, npm_cli=None) / "src-serpens"
    project = desktop / "serpens.toml"
    settings = project.read_text().replace("[app]", "[app]\ndecorations = false\nminimize_to_tray = true")
    if custom:
        settings = settings.replace('windows = ["main"]', 'windows = ["main", "popup"]')
        settings += '\n[app.tray]\nmenu_window = "popup"\n'
    project.write_text(settings)
    with (desktop / "capabilities.toml").open("a") as file:
        file.write('\n[[capabilities.grants]]\npermission = "serpens:window-control"\nallow = ["is-decorated"]\n')
        if custom:
            file.write("""
[[capabilities]]
windows = ["popup"]
platforms = ["macos"]
origin = "app"
[[capabilities.grants]]
permission = "serpens:tray-action"
allow = ["open", "dismiss"]
""")
    config = ProjectConfig.load(desktop, mode=mode)
    app = load_app(config)
    assert app.paths.app_data_dir().name == "mac-smoke"
    plan = prepare_plugins(config, app, platform="macos")
    with plan.activate(app) as plugins:
        with _host(config, app, tmp_path / "profile", None, plugins, visible=True) as host:
            main = host.windows["main"]
            assert main.run("await window.serpens.invoke('app.ping',{scope:'desktop', name:'macOS'})") == {
                "message": "Hello, macOS!"}
            assert main.run("await window.serpens.invoke('app.ping',{scope:'other', name:'macOS'})"
                            ".catch(e=>e.message)") == "PERMISSION_DENIED"
            assert main.run("await window.serpens.invoke('serpens.window.control',"
                            "{action:'is-decorated',value:''})") is False
            original = main.session.id
            main.minimize_to_tray()
            assert main.tray is not None and not main.widget.isVisible()
            if custom:
                popup = host.windows["popup"]
                assert not popup.widget.isVisible()
                assert not popup.control("is-decorated", None)
                action = "await window.serpens.invoke('serpens.tray.action',{action:'%s'}).catch(e=>e.message)"
                assert main.run(action % "open") == "PERMISSION_DENIED"
                assert popup.run(action % "exit") == "PERMISSION_DENIED"
                for name in ("dismiss", "open"):
                    main.tray.button().performClick_(None)
                    assert popup.widget.isVisible()
                    assert popup.run(action % name) is True
                    assert not popup.widget.isVisible()
            else:
                assert main.tray.menu().numberOfItems() == 2
                main.tray.menu().performActionForItemAtIndex_(0)
            assert main.tray is None and main.widget.isVisible()
            assert main.session.id == original
