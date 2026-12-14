from pathlib import Path
import json

import pytest

from serpens.ipc.authority import Authority, Peer
from serpens.ipc.protocol import Command, Session
from serpens.runtime import Runtime

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def shortcuts(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "plugins/global-shortcut/src"))
    import serpens_global_shortcut
    return serpens_global_shortcut


class Backend:
    def __init__(self):
        self.active = {}
        self.conflicts = set()

    def register(self, token, modifiers, key):
        if key in self.conflicts:
            raise OSError("conflict")
        self.active[token] = (modifiers, key)

    def unregister(self, token):
        del self.active[token]


def test_aliases_and_invalid_bindings(shortcuts):
    assert shortcuts.parse("shift+CommandOrControl+k") == shortcuts.parse("CTRL + Shift + K")
    for bad in ("", "F12", "Ctrl+F12", "Ctrl+Control+K", "Ctrl+Ctrl", "A", "Win+L", "Alt+Tab", "Ctrl+ñ"):
        with pytest.raises(ValueError):
            shortcuts.parse(bad)
    with pytest.raises(ValueError):
        shortcuts.Shortcuts({"a": "Control+K", "b": "Ctrl+k"}, Backend())


def test_batch_conflict_does_not_remove_preexisting_or_leak_callbacks(shortcuts):
    backend = Backend()
    service = shortcuts.Shortcuts({"a": "Ctrl+A", "b": "Alt+B", "c": "Ctrl+C"}, backend)
    events = []
    assert service.register(["a"], events.append)["ok"]
    token, = backend.active
    assert service.register(["a"], events.append)["code"] == "ALREADY_REGISTERED"
    backend.conflicts.add(ord("C"))
    assert service.register(["b", "c"], events.append)["code"] == "UNAVAILABLE"
    assert list(backend.active) == [token]
    service.pressed(token, 2, ord("A"))
    assert events == [{"action": "a", "state": "Pressed", "shortcut": "Ctrl+A", "id": token}]
    service.unregister_all()
    service.pressed(token, 2, ord("A"))
    assert len(events) == 1 and not backend.active


def test_owner_scoping_and_repeated_releases(shortcuts):
    backend = Backend()
    service = shortcuts.Shortcuts({"a": "Ctrl+A"}, backend)
    other = object()
    for i in range(100):
        assert service.register(["a"], lambda *_: None)["ok"]
        assert service.is_registered("a")
        assert not service.is_registered("a", owner=other)
        assert not service.unregister(["a"], owner=other)["ok"]
        assert backend.active
        assert service.unregister_all()["ok"]
        assert not backend.active


def test_each_scope_is_checked_before_admission():
    authority = Authority.parse(b"""
[[capabilities]]
windows = ["main"]
platforms = ["windows"]
origin = "app"
[[capabilities.grants]]
permission = "shortcuts:register"
allow = ["a", "b"]
deny = ["b"]
""")
    calls = []
    command = Command("shortcuts:register", "actions", {"actions": list},
                      lambda actions: calls.append(actions), each_scope=True)
    with Runtime() as runtime:
        session = Session("brownfield", "window", Peer("main", "windows", "app"), authority, [],
                          {"shortcuts.register": command}, {}, runtime)
        session.ready = True
        for actions, error in [(["a", "b"], "PERMISSION_DENIED"), (["a", "unknown"], "PERMISSION_DENIED"),
                               ([], "INVALID_ARGUMENT"), (["a", {}], "INVALID_ARGUMENT"),
                               (["a", "a"], "INVALID_ARGUMENT")]:
            result = session.receive(json.dumps({"session": session.id, "v": 1, "type": "invoke", "id": "1",
                                                 "command": "shortcuts.register", "args": {"actions": actions}}))
            assert result["error"]["code"] == error
            assert not session.pending
    assert calls == []
