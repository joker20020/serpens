import json
import os

from serpens.__main__ import load_app
from serpens.config import ProjectConfig
from serpens.plugins import prepare_plugins
from serpens.scaffold import create_project


def exercise_drop(window, path):
    """Feed a CF_HDROP IDataObject to the actual registered IDropTarget."""
    import ctypes as c
    from ctypes import wintypes as w
    import struct
    from serpens.host.win32 import P, PTR, WIN, HRESULT, api, call
    from serpens.host.win32_drop import Format, Medium

    kernel = c.WinDLL("kernel32")
    allocate = api(kernel, "GlobalAlloc", P, w.UINT, c.c_size_t)
    lock = api(kernel, "GlobalLock", P, P)
    unlock = api(kernel, "GlobalUnlock", w.BOOL, P)
    payload = struct.pack("<5I", 20, 0, 0, 0, 1) + str(path).encode("utf-16-le") + bytes(4)

    @WIN(HRESULT, P, PTR(Format), PTR(Medium))
    def get_data(_, fmt, result):
        if fmt.contents.format != 15:
            return -2147221404
        handle = allocate(2, len(payload))
        target = lock(handle)
        if not target:
            return -2147024882
        c.memmove(target, payload, len(payload))
        unlock(handle)
        result[0] = Medium(1, handle, None)
        return 0

    vtable = (P * 4)(None, None, None, c.cast(get_data, P))
    source = c.cast(vtable, P)
    target = c.byref(window.desktop.drop_target.instance)
    effect = w.DWORD(1)
    point = w.POINT(40, 50)
    payload_args = P, w.DWORD, w.POINT, PTR(w.DWORD)
    call(target, 3, payload_args, c.byref(source), 0, point, c.byref(effect))
    call(target, 4, payload_args[1:], 0, point, c.byref(effect))
    call(target, 5, ())
    call(target, 3, payload_args, c.byref(source), 0, point, c.byref(effect))
    call(target, 6, payload_args, c.byref(source), 0, point, c.byref(effect))
    assert effect.value == 1


def test_window_lifecycle_and_native_controls(native_windows, tmp_path):
    native = native_windows
    desktop = create_project(tmp_path / "desktop-native", template="vanilla", desktop_only=False,
                             framework_wheel=None, npm_cli=None) / "src-serpens"
    manifest = desktop / "serpens.toml"
    manifest.write_text(manifest.read_text(encoding="utf-8").replace(
        'windows = ["main"]', 'windows = ["main", "panel", "nested"]\ndeferred_windows = ["panel", "nested"]'), encoding="utf-8")
    with (desktop / "capabilities.toml").open("a", encoding="utf-8") as file:
        file.write("""
[[capabilities.grants]]
permission = "serpens:window-manage"
allow = ["list", "create:panel", "get:panel", "destroy:panel", "webview:panel", "set-title:panel",
    "child:nested", "get:nested", "set-auto-resize:panel", "set-position:panel", "outer-position:panel", "inner-size:panel",
    "title:panel", "inner-size", "set-size", "set-position", "outer-position", "available-monitors",
    "current-monitor", "set-zoom", "zoom", "set-resizable", "is-resizable", "set-fullscreen", "is-fullscreen",
    "set-overlay-icon", "set-progress-bar", "set-always-on-top", "is-always-on-top", "set-background-color", "set-icon", "prevent-close"]
[[capabilities.grants]]
permission = "serpens:system-listen"
allow = ["tauri://resize", "tauri://close-requested", "tauri://drag-enter", "tauri://drag-over",
         "tauri://drag-leave", "tauri://drag-drop"]
[[capabilities.grants]]
permission = "serpens:app-control"
allow = ["profiles", "clear-profile"]
[[capabilities.grants]]
permission = "serpens:menu"
allow = ["install", "remove", "install-app", "remove-app"]
[[capabilities.grants]]
permission = "serpens:menu-listen"
allow = ["toggle"]
[[capabilities.grants]]
permission = "serpens:tray"
allow = ["create", "get", "update", "remove"]
[[capabilities]]
windows = ["panel"]
platforms = ["windows"]
origin = "app"
[[capabilities.grants]]
permission = "serpens:window-manage"
allow = ["reparent:nested"]
""")
    config = ProjectConfig.load(desktop, mode=native.mode)
    app = load_app(config)
    plan = prepare_plugins(config, app, platform="windows")
    with plan.activate(app) as plugins:
        host = native.make_host(desktop, tmp_path / "profile", native.mode, commands=app.commands,
                                topics=app.topics, plugins=plugins, visible=True)
        with native.running(host):
            main = host.windows["main"]

            def run(operation, data=None, instance="", window=main):
                args = dict(operation=operation, value={"data": data}, instance=instance)
                return window.run(f"await window.serpens.invoke('serpens.window.manage', {json.dumps(args)})"
                                  ".catch(e => e.message)")

            def menu(name, action, **value):
                args = dict(action=action, value=value)
                return main.run(f"await window.serpens.invoke('serpens.{name}.control', {json.dumps(args)})")

            assert main.desktop.drop_target is not None
            assert menu("app", "profiles")
            assert menu("app", "clear-profile", id="not-the-current-profile") == {"error": "INVALID_ARGUMENT"}
            assert menu("app", "clear-profile") is True
            assert len(run("list")) == 1
            assert run("create:main") == "PERMISSION_DENIED"
            assert menu("menu", "install-app", items=[{"id": "toggle", "text": "Toggle"}])
            old = run("create:panel")["instance"]
            host.wait(lambda: host.windows["panel"].ready, "deferred window ready")
            panel = host.windows["panel"]
            assert panel.desktop.menus.bar.owner is main.desktop.menus
            assert menu("menu", "remove-app")
            assert panel.desktop.menus.bar is None and main.desktop.menus.bar is None
            assert run("list", window=panel) == "PERMISSION_DENIED"
            assert run("create:panel") == {"error": "INVALID_ARGUMENT"}
            assert run("set-title:panel", "hello", old)
            assert run("title:panel", instance=old) == "hello"
            child = run("child:nested")
            assert child["parent"] == "main"
            host.wait(lambda: host.windows["nested"].ready, "owned window ready")
            assert run("reparent:nested", instance=child["instance"], window=panel)
            assert run("get:nested")["parent"] == "panel"
            assert run("destroy:panel", instance=old)
            host.wait(lambda: set(host.windows) == {"main"}, "destroyed dynamic window and its child")
            second = run("webview:panel")
            assert second["embedded"] and second["parent"] == "main"
            host.wait(lambda: host.windows["panel"].ready, "embedded webview ready")
            assert run("set-title:panel", "stale", old) == {"error": "STALE_WINDOW"}
            key = second["instance"]
            assert run("set-position:panel", {"x": 8, "y": 15}, key)
            assert run("outer-position:panel", instance=key) == {"x": 8, "y": 15}
            assert run("set-auto-resize:panel", True, key)
            assert run("set-size", {"width": 594, "height": 302})
            host.wait(lambda: host.windows["panel"].bounds == main.bounds, "child fills parent")
            assert run("inner-size:panel", instance=key) == {"width": 594, "height": 302}
            assert run("outer-position:panel", instance=key) == {"x": 0, "y": 0}
            assert run("destroy:panel", instance=key)
            host.wait(lambda: "panel" not in host.windows, "embedded webview destroyed")
            assert main.run("""await (async () => {
              window.sizes = []; window.options = []; window.drops = [];
              for (const kind of ["enter","over","leave","drop"]) {
                await window.serpens.listen("serpens.system", {event:"tauri://drag-"+kind}, e=>drops.push(e));
              }
              await window.serpens.listen("serpens.system", {event:"tauri://resize"}, e=>sizes.push(e.payload));
              await window.serpens.listen("serpens.menu.selected", {id:"toggle"}, e=>options.push(e));
              await window.serpens.listen("serpens.system", {event:"tauri://close-requested"}, async e=>{
                await window.serpens.invoke("serpens.window.manage", {
                  operation:"prevent-close", instance:"", value:{data:e.payload.id}
                });
                window.prevented = true;
              });
              return true;
            })()""")
            exercise_drop(main, manifest)
            host.wait(lambda: main.evaluate("drops.length") == 5, "native drag events")
            assert main.evaluate("drops.map(d => d.event)") == [
                "tauri://drag-" + name for name in ("enter", "over", "leave", "enter", "drop")]
            assert main.evaluate("drops[4].payload.paths") == [str(manifest)]
            assert run("current-monitor") in run("available-monitors")
            assert run("set-size", {"width": 501, "height": 353}) is True
            assert run("inner-size") == {"width": 501, "height": 353}
            host.wait(lambda: main.evaluate("sizes.length") > 0, "native resize event")
            assert run("set-position", {"x": 115, "y": 120})
            assert run("outer-position") == {"x": 115, "y": 120}
            assert run("set-zoom", 1.25) is True
            assert run("zoom") == 1.25
            assert run("set-background-color", "#112233") is True
            assert run("set-icon", "serpens.ico") is True
            for field in ("resizable", "fullscreen", "always-on-top"):
                for value in (True, False):
                    assert run(f"set-{field}", value) is True
                    assert run(f"is-{field}") is value
            items = [{"id": "group", "text": "Options", "items": [
                {"id": "toggle", "text": "Preview", "checked": False, "accelerator": "Ctrl+P"},
                {"id": "line", "separator": True}, {"id": "image", "text": "Image", "icon": "serpens.ico"}]}]
            assert menu("menu", "install", items=items) is True
            from serpens.host import win32
            win32.send_message(main.hwnd, 0x111, 1, 0)
            host.wait(lambda: main.evaluate("options.length") == 1, "native selection")
            assert main.evaluate("options[0].checked") is True
            assert menu("menu", "remove")
            assert menu("tray", "create", id="app", visible=False, items=items)
            assert menu("tray", "update", id="app", tooltip="new")
            if os.getenv("SERPENS_TEST_NOTIFY_ICON") == "1":
                assert run("set-progress-bar", {"state": "normal", "progress": 30}) is True
                assert run("set-progress-bar", {"state": "none", "progress": 0}) is True
                assert run("set-overlay-icon", "serpens.ico") is True
                assert run("set-overlay-icon", "") is True
                assert menu("tray", "update", id="app", visible=True)
                assert menu("tray", "create", id="another", icon="serpens.ico")
                assert menu("tray", "update", id="app", icon="serpens.ico")
                assert menu("tray", "remove", id="another")
            assert menu("tray", "get", id="app")["tooltip"] == "new"
            assert menu("tray", "remove", id="app")
            assert menu("tray", "create", id="second", visible=False)
            win32.send_message(main.hwnd, 0x10, 0, 0)
            host.wait(lambda: main.evaluate("window.prevented") is True, "close interception")
            assert main.alive and main.desktop.closing is None
            main.reload()
            assert menu("tray", "get", id="second") is None
