import sys

import pytest

from serpens.__main__ import _host, load_app
from serpens.config import ProjectConfig
from serpens.plugins import prepare_plugins
from serpens.scaffold import create_project

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="requires native AppKit and WebKit")


@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
def test_mac_host(mode, tmp_path, monkeypatch):
    from serpens.host import macos

    serve = macos.webkit_resource

    def observe(host, uri, view):
        data, mime, status, headers = serve(host, uri, view)
        print(status, mime, uri.partition("?")[0], flush=True)
        return data, mime, status, headers

    monkeypatch.setattr(macos, "webkit_resource", observe)
    desktop = create_project(tmp_path / "mac-smoke", template="vanilla", desktop_only=False,
                             framework_wheel=None, npm_cli=None) / "src-serpens"
    project = desktop / "serpens.toml"
    project.write_text(project.read_text().replace("[app]", "[app]\ndecorations = false\nminimize_to_tray = true"))
    with (desktop / "capabilities.toml").open("a") as file:
        file.write('\n[[capabilities.grants]]\npermission = "serpens:window-control"\nallow = ["is-decorated"]\n')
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
            main.minimize_to_tray()
            assert main.tray is not None and not main.widget.isVisible()
            main.restore_from_tray()
            assert main.tray is None and main.widget.isVisible()
