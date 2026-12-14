from serpens.__main__ import load_app
from serpens.config import ProjectConfig
from serpens.plugins import prepare_plugins
from serpens.scaffold import create_project


def test_frameless_window_controls_are_scoped(native, tmp_path):
    desktop = create_project(tmp_path / "window-api", template="vanilla", desktop_only=False,
                             framework_wheel=None, npm_cli=None) / "src-serpens"
    manifest = desktop / "serpens.toml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace(
        'windows = ["main"]', 'windows = ["main", "settings"]\ndecorations = false'), encoding="utf-8")
    with (desktop / "capabilities.toml").open("a", encoding="utf-8") as file:
        file.write("""
[[capabilities.grants]]
permission = "serpens:window-control"
allow = ["is-decorated", "set-decorations", "title", "set-title", "label", "hide", "is-visible"]
deny = ["hide"]

[[capabilities.grants]]
permission = "serpens:app-info"
allow = ["identifier"]
""")
    config = ProjectConfig.load(desktop, mode=native.mode)
    app = load_app(config)
    plan = prepare_plugins(config, app, platform=native.platform)
    with plan.activate(app) as plugins:
        host = native.make_host(desktop, tmp_path / "profile", native.mode, commands=app.commands,
                                topics=app.topics, plugins=plugins, visible=True)
        with native.running(host):
            main, other = host.windows["main"], host.windows["settings"]
            command = "await window.serpens.invoke('serpens.window.control', "

            def invoke(action, value="", window=main):
                return window.run(command + f"{{action:'{action}', value:'{value}'}}).catch(e => e.message)")

            assert invoke("label") == "main"
            assert invoke("is-decorated") is False
            assert invoke("is-visible") is True
            assert invoke("set-decorations", "true") is True
            assert invoke("is-decorated") is True
            assert invoke("set-title", "New window") is True
            assert invoke("title") == "New window"
            assert invoke("hide") == "PERMISSION_DENIED"
            assert invoke("set-decorations", "true", other) == "PERMISSION_DENIED"
            assert main.run(command + "{action:'title',value:'',label:'settings'}).catch(e=>e.message)") == "INVALID_ARGUMENT"
            assert main.run("await window.serpens.invoke('serpens.app.info',{field:'identifier'})") == "window-api"
            assert main.run("await window.serpens.invoke('serpens.app.info',{field:'version'}).catch(e=>e.message)") == "PERMISSION_DENIED"
            stale = main.session.window_handle
            main.reload()
            pending = stale.set_decorations(False)
            host.wait(pending.done, "stale window operation")
            assert isinstance(pending.exception(), RuntimeError)
            assert invoke("is-decorated") is True
