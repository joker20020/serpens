"""Platform-independent model, close interception and native menu lifecycle contracts."""

from types import SimpleNamespace

import pytest

from serpens.host.webkit import WebKitSession
from serpens.host.webkit_controls import control, tick
from serpens.host.webkit_menu import Menus, entries


def test_native_menu_roles_and_validation(tmp_path):
    window = SimpleNamespace(platform="linux", app=SimpleNamespace(config=SimpleNamespace(root=tmp_path)))
    options = [{"id": "view", "text": "View", "enabled": False, "items": [
        {"id": "toggle", "checked": False, "text": "Toggle", "accelerator": "Alt+Ctrl+X"}]}]
    model = entries(window, options)
    item = model[0]["items"][0]
    assert item["enabled"] is False and item["shortcut"] == (("ALT", "CTRL"), "X")
    assert "enabled" not in options[0]["items"][0]
    with pytest.raises(ValueError, match="Duplicate"):
        entries(window, options + [{"id": "toggle", "text": "Second"}])
    with pytest.raises(ValueError, match="accelerator"):
        entries(window, options + [{"id": "edit", "text": "Edit", "accelerator": "Ctrl+Alt+X"}])
    with pytest.raises(ValueError, match="PNG"):
        entries(window, [{"id": "edit", "text": "Edit", "icon": "../preview.png"}])
    with pytest.raises(NotImplementedError):
        entries(window, [{"id": "edit", "text": "Edit", "nativeIcon": "AddTemplate"}])


def test_pending_registration_revoked_on_navigation(monkeypatch):
    pending = []

    class Tray:
        def __init__(self, owner, options, icon, items):
            self.options = options
            self.closed = False

        def open(self, complete):
            pending.append((self, complete))

        def close(self):
            self.closed = True

    monkeypatch.setattr(Menus, "adapter", SimpleNamespace(Tray=Tray))
    app = SimpleNamespace(config=SimpleNamespace(linux_icon=None))
    menus = Menus(SimpleNamespace(platform="linux", app=app, closed=False))
    first = menus.tray("create", {"id": "status"})
    original, registered = pending.pop()
    registered(True)
    assert first.result()
    changed = menus.tray("update", {"id": "status", "title": "New"})
    replacement, registered = pending.pop()
    registered(False)
    assert changed.result() == {"error": "NATIVE_ERROR"} and replacement.closed
    assert menus.icons["status"] is original
    pending_update = menus.tray("update", {"id": "status", "title": "Changed"})
    replacement, registered = pending.pop()
    menus.close()
    registered(True)
    assert original.closed and replacement.closed and pending_update.cancelled()
    assert not menus.icons and not menus.pending


def test_webkit_pending_close_token_and_timeout():
    window = WebKitSession()
    window.ready = True
    window.session = SimpleNamespace(system_event=lambda *_: 1)
    closed = []
    window.close = lambda: closed.append(True)
    assert window.intercept_close()
    token, _ = window.pending_close
    with pytest.raises(ValueError):
        control(window, "prevent-close", "wrong")
    assert control(window, "prevent-close", token)
    assert window.pending_close is None
    assert window.intercept_close()
    window.pending_close = ("expired", 0)
    tick(window)
    assert closed == [True]
