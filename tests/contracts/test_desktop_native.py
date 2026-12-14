"""Exercise GTK/AppKit adapters without touching any user clipboard or startup preferences."""

from concurrent.futures import Future
import sys
from types import SimpleNamespace

import pytest

from serpens import AppPaths, CommandContext
from serpens.extensions import native, launch
from serpens.extensions.interaction import Dialog, Clipboard


def test_launcher_progress_and_badge_limits():
    from serpens.desktop import validate
    from serpens.host.webkit_controls import _launcher_update

    for bad in (-1, 101, True, "1"):
        assert not validate("set-progress-bar", {"state": "normal", "progress": bad})
    assert not validate("set-progress-bar", {"state": "bad", "progress": 0})
    assert not validate("set-badge-count", -1)
    assert validate("set-badge-count", None)
    assert validate("set-progress-bar", {"state": "normal", "progress": 100})
    app = SimpleNamespace(GLib=SimpleNamespace(Variant=lambda key, value: (key, value)))
    with pytest.raises(NotImplementedError):
        _launcher_update(app, "set-progress-bar", {"state": "paused", "progress": 50})


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setattr(AppPaths, "app_data_dir", lambda _: tmp_path / "data")
    return SimpleNamespace(root=tmp_path, package_id="example", plugin_options={},
                           plugins=(("autostart", "serpens-autostart"),))


class Owner:
    def run_on_ui(self, fn):
        result = Future()
        result.set_result(fn())
        return result


def test_linux_startup_ownership(config, monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "linux")
    service = launch.AutoStart("autostart", config)
    assert service.call("enable", "app")["code"] == "NOT_INSTALLED"
    entry = tmp_path / "autostart" / "serpens-example.desktop"
    data = b"[Desktop Entry]\\nExec=/usr/bin/example\\n"
    monkeypatch.setattr(launch, "_linux_startup_entry", lambda cfg: (entry, data))
    assert not service.call("status", "app")["value"]["enabled"]
    assert service.call("enable", "app")["value"]["enabled"]
    assert entry.read_bytes() == data
    assert service.call("status", "app")["value"]["enabled"]
    launch.remove_autostart(config)
    launch.remove_autostart(config)
    assert not entry.exists()
    entry.write_bytes(b"foreign")
    assert service.call("enable", "app")["code"] == "FOREIGN_ENTRY"
    launch.remove_autostart(config)
    assert entry.read_bytes() == b"foreign"


def test_macos_login_item(config, monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "darwin")
    root = tmp_path / "Example.app"
    bundle = SimpleNamespace(bundlePath=lambda: str(root))
    helper = SimpleNamespace(state=0)

    def change(enabled):
        helper.state = int(enabled)
        return True, None

    helper.status = lambda: helper.state
    helper.registerAndReturnError_ = lambda _: change(True)
    helper.unregisterAndReturnError_ = lambda _: change(False)
    monkeypatch.setitem(sys.modules, "Foundation", SimpleNamespace(NSBundle=SimpleNamespace(mainBundle=lambda: bundle)))
    monkeypatch.setitem(sys.modules, "ServiceManagement", SimpleNamespace(
        SMAppService=SimpleNamespace(mainAppService=lambda: helper), SMAppServiceStatusEnabled=1,
        SMAppServiceStatusNotRegistered=0))
    service = launch.AutoStart("autostart", config)
    assert service.call("enable", "app")["code"] == "NOT_INSTALLED"
    config.root = root / "Contents/Resources/serpens/app"
    assert service.call("enable", "app")["value"]["enabled"]
    launch.remove_autostart(config)
    assert not helper.state
    helper.state = 2
    assert not service.call("status", "app")["value"]["enabled"]


def test_gtk_dialog_clipboard(config, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    ctx = CommandContext(window=Owner())
    state = SimpleNamespace(status=0, destroyed=0)

    class DialogPanel:
        def set_modal(self, modal):
            assert modal

        def connect(self, _, response):
            self.response = response

        def get_file(self):
            return SimpleNamespace(get_path=lambda: "note")

        def show(self):
            self.response(self, state.status)

        def destroy(self):
            state.destroyed += 1

    gtk = SimpleNamespace(FileChooserAction=SimpleNamespace(OPEN=1, SAVE=2), ResponseType=SimpleNamespace(YES=1, ACCEPT=2),
                          FileChooserNative=SimpleNamespace(new=lambda *_: DialogPanel()),
                          ButtonsType=SimpleNamespace(YES_NO=1), MessageType=SimpleNamespace(QUESTION=1),
                          MessageDialog=lambda **_: DialogPanel())
    board = SimpleNamespace()
    board.set_content = lambda item: setattr(board, "value", item) or True
    board.read_text_async = lambda _, fn: fn(board, None)
    board.read_text_finish = lambda result: board.value[1].decode("utf-8")
    gdk = SimpleNamespace(Display=SimpleNamespace(
        get_default=lambda: SimpleNamespace(get_clipboard=lambda: board)),
        ContentProvider=SimpleNamespace(new_for_bytes=lambda *args: args))
    glib = SimpleNamespace(Bytes=SimpleNamespace(new=lambda v: v))
    monkeypatch.setattr(native, "_gtk", lambda: (gtk, gdk, glib))
    service = Dialog("dialog", config)
    service.options["resources"] = {"select": {"title": "Demo", "message": "confirm"}}
    assert service.call("open", "select", context=ctx)["value"]["path"] is None
    state.status = 2
    assert service.call("save", "select", context=ctx)["value"]["path"] == "note"
    state.status = 1
    assert service.call("confirm", "select", context=ctx)["value"]["accepted"]
    assert state.destroyed == 3
    clip = Clipboard("clipboard", config)
    assert clip.call("read", "text")["code"] == "NO_WINDOW"
    assert clip.call("write", "text", context=ctx, text="你好")["ok"]
    assert clip.call("read", "text", context=ctx)["value"]["text"] == "你好"
    native.clipboard(ctx, image=True, value=b"image")
    assert board.value == ("image/png", b"image")


def test_mac_dialog_clipboard(config, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    ctx = CommandContext(window=Owner())
    panel = SimpleNamespace(status=0, setTitle_=lambda title: None,
                            setAllowsMultipleSelection_=lambda _: None,
                            URL=lambda: SimpleNamespace(path=lambda: "/doc"))
    panel.runModal = lambda: panel.status
    store = {}

    def write(value, kind):
        store[kind] = value
        return True

    board = SimpleNamespace(setString_forType_=write, setData_forType_=write, clearContents=store.clear,
                            dataForType_=store.get, stringForType_=store.get)
    ns = SimpleNamespace(NSOpenPanel=SimpleNamespace(openPanel=lambda: panel),
                         NSSavePanel=SimpleNamespace(savePanel=lambda: panel),
                         NSModalResponseOK=1, NSPasteboard=SimpleNamespace(generalPasteboard=lambda: board),
                         NSPasteboardTypeString="text", NSPasteboardTypePNG="png", NSPasteboardTypeTIFF="tiff")
    monkeypatch.setitem(sys.modules, "AppKit", ns)
    monkeypatch.setitem(sys.modules, "Foundation", SimpleNamespace(
        NSData=SimpleNamespace(dataWithBytes_length_=lambda payload, size: payload[:size])))
    service = Dialog("dialog", config)
    service.options["resources"] = {"select": {"title": "Demo"}}
    assert service.call("open", "select", context=ctx)["value"]["path"] is None
    panel.status = 1
    assert service.call("save", "select", context=ctx)["value"]["path"] == "/doc"
    clip = Clipboard("clipboard", config)
    assert clip.call("read", "text", context=ctx)["code"] == "EMPTY"
    assert clip.call("write", "text", context=ctx, text="测试")["ok"]
    assert clip.call("read", "text", context=ctx)["value"]["text"] == "测试"
    native.clipboard(ctx, image=True, value=b"image")
    assert native.clipboard(ctx, image=True) == b"image"
