from serpens.__main__ import load_app
from serpens.app import show_tray_window
from serpens.config import ProjectConfig
from serpens.plugins import prepare_plugins
from serpens.scaffold import create_project


def test_hidden_menu_window_with_scoped_tray_actions(native, tmp_path, monkeypatch):
    desktop = create_project(tmp_path / "tray-app", template="vanilla", desktop_only=False,
                             framework_wheel=None, npm_cli=None) / "src-serpens"
    project = desktop / "serpens.toml"
    project.write_text(project.read_text(encoding="utf-8").replace(
        'windows = ["main"]', 'windows = ["main", "popup"]\nminimize_to_tray = true') + """
[app.tray]
menu_window = "popup"
menu_width = 250
menu_height = 180
""", encoding="utf-8")
    with (desktop / "capabilities.toml").open("a", encoding="utf-8") as file:
        file.write("""
[[capabilities]]
windows = ["popup"]
platforms = ["windows", "linux"]
origin = "app"
[[capabilities.grants]]
permission = "serpens:tray-action"
allow = ["open", "dismiss"]
""")
    config = ProjectConfig.load(desktop, mode=native.mode)
    app = load_app(config)
    plan = prepare_plugins(config, app, platform=native.platform)
    with plan.activate(app) as plugins:
        host = native.make_host(desktop, tmp_path / "profile", native.mode, commands=app.commands,
                                topics=app.topics, plugins=plugins, visible=True)
        with native.running(host):
            main, popup = host.windows["main"], host.windows["popup"]
            original = main.session.id
            assert not popup.control("is-visible", None)
            assert not popup.control("is-decorated", None)

            def tray(window, action):
                return window.run("await window.serpens.invoke('serpens.tray.action',"
                                  f"{{action:'{action}'}}).catch(e=>e.message)")

            assert tray(main, "open") == "PERMISSION_DENIED"
            assert tray(popup, "exit") == "PERMISSION_DENIED"
            if native.platform == "windows":
                from serpens.host import win32, win32_tray as shell
                monkeypatch.setattr(shell, "notify_icon", lambda *_: True)
                # The shell reports a screen position and requests a real native popup.
                main.control("minimize", None)
                assert main.tray.hidden
                win32.send_message(main.hwnd, shell.TRAY_CALLBACK, 0, (shell.ICON_ID << 16) | shell.WM_CONTEXTMENU)
            else:
                assert show_tray_window(host)
            assert popup.control("is-visible", None)
            if native.platform == "windows":
                # Simulate losing activation without moving the user's foreground window.
                popup.menu_focused = True
                with monkeypatch.context() as mocked:
                    mocked.setattr(win32, "foreground_window", lambda: main.hwnd)
                    popup.update_bounds()
                    assert not popup.control("is-visible", None)
                assert show_tray_window(host)
            assert tray(popup, "dismiss") is True
            assert not popup.control("is-visible", None)
            assert show_tray_window(host)
            assert tray(popup, "open") is True
            assert not popup.control("is-visible", None)
            assert main.control("is-visible", None)
            assert main.session.id == original
