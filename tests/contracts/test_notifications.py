"""Notification policy and durable action contracts without WinRT or a desktop."""

from pathlib import Path
import sqlite3
from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest


class Backend:
    state = "granted"

    def __init__(self):
        self.sent = {}
        self.fail = False

    def status(self):
        return self.state

    def show(self, key, xml, expires, quiet, callback, capacity):
        if self.fail:
            raise OSError("native failure")
        self.sent[key] = ET.fromstring(xml)

    def cancel(self, key):
        del self.sent[key]

    @property
    def toast(self):
        return next(iter(self.sent.values()))


@pytest.fixture
def plugin(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2] / "plugins/notifications/src"))
    import serpens_notifications as api

    (tmp_path / "bell.png").touch()
    options = {"app_icon": "bell.png", "icons": {"bell": "bell.png"}, "capacity": 1, "per_minute": 2,
               "categories": {"test": {"actions": ["read"], "icons": ["bell"]}}}
    config = SimpleNamespace(build=SimpleNamespace(protocols=[]), identifier="org.example.demo", root=tmp_path, windows=["main"],
                             plugin_options={"notifications": options})
    monkeypatch.setattr(api, "_installed", lambda _: True)
    monkeypatch.setattr(api, "_database", lambda _: tmp_path / "state.sqlite")
    service = api.Notifications(api.Settings(config), api._database(config), Backend())
    return api, config, service


@pytest.mark.parametrize("setting,value", [
    ("icons", {"bad": "../bell.png"}), ("app_icon", "bad.ico"), ("categories", {"test": {"icons": ["bad"]}}),
    ("fallback_window", "other"), ("capacity", 0), ("ttl_seconds", -1), ("per_minute", True), ("other", 1),
])
def test_configuration(plugin, setting, value):
    api, config, _ = plugin
    config.plugin_options["notifications"][setting] = value
    with pytest.raises(ValueError):
        api.Settings(config)


def test_policy_and_limits(plugin):
    _, _, service = plugin
    backend = service.backend
    for state in ("denied", "unsupported", "unknown", "undecided", "granted"):
        backend.state = state
        assert service.is_permission_granted("test") == (state == "granted")
        assert service.request_permission("test")["state"] == state
        if state in ("denied", "unsupported"):
            assert service.send_notification("test", "id", "title")["state"] == state
    for fields in ({"title": " "}, {"title": "a"*129}, {"body": "a"*1025}, {"title": "a\0"},
                   {"id": "../"}, {"icon": "file:///a"}, {"action": "other"}):
        args = {"category": "test", "title": "test", "id": "id", **fields}
        assert service.send_notification(**args)["code"] == "INVALID_ARGUMENT"
    assert not backend.sent
    backend.state = "unknown"
    assert service.send_notification("test", "id", "<&>", "消息", "bell")["state"] == "submitted"
    assert backend.toast.find(".//text").text == "<&>"
    assert backend.toast.find(".//image").get("src").startswith("file:")
    assert not backend.toast.get("launch")
    assert service.send_notification("test", "new", "other")["code"] == "QUEUE_FULL"
    assert service.send_notification("test", "id", "replacement")["state"] == "submitted"
    assert service.cancel_notification("test", "id")["state"] == "cancelled"
    assert not backend.sent
    assert service.send_notification("test", "new", "other")["code"] == "RATE_LIMITED"
    service.backend = None
    assert service.permission_status("test") == {"state": "unsupported", "code": "NOT_INSTALLED"}


def test_ticket_replacement_replay_and_rollback(plugin):
    api, config, service = plugin
    def send():
        return service.send_notification("test", "id", "Hello", action="read")

    assert send()["state"] == "submitted"
    old = service.backend.toast.get("launch")
    service.backend.fail = True
    assert send()["code"] == "SUBMISSION_FAILED"
    service.backend.fail = False
    assert send()["state"] == "submitted"
    url = service.backend.toast.get("launch")
    for wrong in (old, url + "?x", "other://activate/" + url.split("/")[-1]):
        with pytest.raises(ValueError):
            api.claim(config, wrong)
    kind, category, token = api.claim(config, url)
    assert (kind, category) == ("notification", "test")
    with pytest.raises(ValueError):
        api.claim(config, url)
    item = dict(value=token, route=category, requestId="key")
    assert service.resolve(item) == dict(category="test", id="id", action="read", requestId="key")
    service.finish(item)
    assert service.resolve(item) is None


def test_python_action_handler_is_exclusive(plugin):
    from serpens.activation import ActivationOptions, Inbox

    api, config, service = plugin
    received = []
    service.send_notification("test", "n", "Test", action="read")
    unregister = service.on_action("test", received.append)
    with pytest.raises(ValueError):
        service.on_action("test", received.append)
    host = SimpleNamespace(windows={"main": SimpleNamespace(ready=True, session=object())})
    with Inbox(ActivationOptions()) as inbox:
        inbox.notifications = service
        assert inbox.enqueue([api.claim(config, service.backend.toast.get("launch"))])
        inbox.pump(host)
        assert not inbox.pending()
        assert received[0]["id"] == "n" and received[0]["action"] == "read"
    unregister()
    assert service.action_handler("test") is None


@pytest.mark.parametrize("change", ["cancel", "expire", "upgrade"])
def test_obsolete_action_rejected(plugin, change):
    api, config, service = plugin
    service.send_notification("test", "id", "Hello", action="read")
    url = service.backend.toast.get("launch")
    if change == "cancel":
        service.cancel_notification("test", "id")
    elif change == "expire":
        with sqlite3.connect(service.path) as db:
            db.execute("UPDATE notices SET expires=0")
        db.close()
    else:
        config.plugin_options["notifications"]["categories"]["test"]["actions"] = []
    with pytest.raises(ValueError):
        api.claim(config, url)
