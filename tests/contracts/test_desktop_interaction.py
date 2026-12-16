"""Desktop side effects stop at controlled OS adapters. No user settings or clipboard are changed."""

from base64 import b64encode, b64decode
from contextlib import nullcontext
from io import BytesIO
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from serpens import AppPaths, CommandContext
from serpens.extensions import launch
from serpens.extensions.interaction import Clipboard, Dialog, Opener
from serpens.extensions.system import Location


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setattr(AppPaths, "app_data_dir", lambda _: tmp_path / "data")
    return SimpleNamespace(root=tmp_path, package_id="example", plugin_options={},
                           plugins=(("autostart", "serpens-autostart"),))


@pytest.mark.parametrize("versioned", [False, True])
def test_upgrade_only_migrates_owned_autostart(config, monkeypatch, tmp_path, versioned):
    values = {}

    def read(key, name):
        if name not in values:
            raise FileNotFoundError
        return values[name]

    winreg = SimpleNamespace(HKEY_CURRENT_USER=1, KEY_QUERY_VALUE=1, KEY_SET_VALUE=2, REG_SZ=1,
                            OpenKey=lambda *_: nullcontext(0), QueryValueEx=read,
                            SetValueEx=lambda key, name, _, kind, value: values.update({name: (value, kind)}),
                            DeleteValue=lambda key, name: values.pop(name))
    monkeypatch.setitem(sys.modules, "winreg", winreg)
    monkeypatch.setattr(launch.sys, "platform", "win32")
    old, new = (tmp_path / ("payload-" + c * 16) for c in "ab")
    if versioned:
        new = tmp_path / "versions" / ("1.2.3-" + "b" * 16)
    for path in (old, new):
        path.mkdir(parents=True)
        (path / "manifest.json").write_bytes(b"{}")
    config.root = old / "app"
    auto = launch.AutoStart("autostart", config)
    assert auto.call("enable", "app")["value"]["enabled"]
    config.root = new / "app"
    assert auto.call("enable", "app")["code"] == "FOREIGN_ENTRY"
    launch.migrate_autostart(config, old)
    assert auto.call("status", "app")["value"]["enabled"]
    launch.remove_autostart(config)
    assert not values
    values["Serpens.example"] = ("another application", 1)
    launch.migrate_autostart(config, old)
    launch.remove_autostart(config)
    assert values["Serpens.example"] == ("another application", 1)


def test_process_launch_and_deep_link(config, monkeypatch, tmp_path):
    from serpens.activation import ActivationOptions, Protocol

    config.activation = ActivationOptions()

    config.build = SimpleNamespace(protocols=(Protocol("open", ("notes",), ("view",), ("/",)),))
    links = launch.DeepLink("deeplink", config)
    assert links.call("routes", "open")["value"]["schemes"] == ["notes"]
    assert links.call("validate", "open", url="notes://view/")["value"]["matched"]
    assert not links.call("validate", "open", url="notes://other/")["ok"]
    assert not links.call("validate", "private", url="notes://view/")["value"]["matched"]
    calls = []
    context = CommandContext(app=SimpleNamespace(quit=lambda: calls.append("exit")))
    process = launch.Process("process", config)
    assert process.call("restart", "app", context=context)["code"] == "NOT_INSTALLED"
    monkeypatch.setattr(launch, "_launcher", lambda _: [str(Path(sys.executable).resolve())])
    monkeypatch.setattr(launch.atexit, "register", lambda fn, args, cwd: calls.append(args))
    assert process.call("restart", "app", context=context)["ok"]
    assert calls == [[str(Path(sys.executable).resolve())], "exit"]


def test_modal_cancellation_and_opener_scope(config, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    class Modal:
        def withdraw(self):
            pass

        def destroy(self):
            pass

    def choose(**kwargs):
        return "test.txt" if kwargs.get("title") == "select" else ""

    tkinter = SimpleNamespace(Tk=Modal, filedialog=SimpleNamespace(askopenfilename=choose, asksaveasfilename=choose),
                              messagebox=SimpleNamespace(askyesno=lambda **_: False))
    monkeypatch.setitem(sys.modules, "tkinter", tkinter)
    dialog = Dialog("dialog", config)
    dialog.options["resources"] = {"open": {"title": "select"}, "cancel": {"title": "cancel", "message": "ask"}}
    assert dialog.call("open", "open")["value"]["path"] == "test.txt"
    assert dialog.call("save", "cancel")["value"]["path"] is None
    assert not dialog.call("confirm", "cancel")["value"]["accepted"]
    opener = Opener("opener", config)
    opener.options["resources"] = {"bad": {"url": "file:///test.txt"}, "help": {"url": "https://example.org"}}
    monkeypatch.setattr(opener, "_open", lambda address: {"url": address})
    assert opener.call("open", "unknown")["code"] == "UNDECLARED_RESOURCE"
    assert opener.call("open", "bad")["code"] == "INVALID_TARGET"
    assert opener.call("open", "help")["value"]["url"] == "https://example.org"


def test_clipboard_codec(config, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    clip = Clipboard("clipboard", config)
    buffer = {}

    def exchange(kind, data=None):
        if data is not None:
            buffer[kind] = data
        return buffer[kind]

    monkeypatch.setattr(clip, "_exchange", exchange)
    assert clip.call("write", "text", text="中文")["ok"]
    assert clip.call("read", "text")["value"]["text"] == "中文"
    assert not clip.call("write", "text", text="bad\0data")["ok"]
    image = pytest.importorskip("PIL.Image")
    png = BytesIO()
    image.new("RGB", (4, 2), "red").save(png, "PNG")
    assert clip.call("image", "image", png=b64encode(png.getvalue()).decode())["ok"]
    restored = clip.call("paste", "image")
    assert image.open(BytesIO(b64decode(restored["value"]["png"]))).getpixel((1, 1)) == (255, 0, 0)


def test_location_consent_is_document_specific(config, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    class Window:
        def run_on_ui(self, fn):
            return SimpleNamespace(result=lambda timeout: fn())

    allowed = SimpleNamespace(name="ALLOWED")
    denied = SimpleNamespace(name="DENIED")
    state = denied
    location = SimpleNamespace(coordinate=SimpleNamespace(latitude=1.0, longitude=2.0, accuracy=3.0))
    api = SimpleNamespace(request_access_async=lambda: SimpleNamespace(status=1, get_results=lambda: state),
                          get_geoposition_async=lambda: SimpleNamespace(status=1, get_results=lambda: location))
    device = SimpleNamespace(GeolocationAccessStatus=SimpleNamespace(ALLOWED=allowed), Geolocator=lambda: api)
    device.Geolocator.request_access_async = api.request_access_async
    monkeypatch.setitem(sys.modules, "winrt.windows.devices.geolocation", device)
    service = Location("geolocation", config)
    ctx = CommandContext(window=Window())
    assert service.call("request", "current", context=ctx)["value"] == {"state": "denied"}
    assert service.call("position", "current", context=ctx)["code"] == "APPROVAL_REQUIRED"
    state = allowed
    assert service.call("request", "current", context=ctx)["value"] == {"state": "allowed"}
    assert service.call("position", "current", context=ctx)["value"]["latitude"] == 1.0
    assert service.call("position", "current", context=CommandContext(window=Window()))["code"] == "APPROVAL_REQUIRED"
