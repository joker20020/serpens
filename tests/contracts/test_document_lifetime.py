from types import SimpleNamespace
from threading import get_ident

import pytest

from serpens import AppHandle
from serpens.app import UiQueue, document_handle
from serpens.ipc.authority import Authority, Peer
from serpens.ipc.protocol import Session, Topic
from serpens.runtime import Runtime


def test_ui_delivery_belongs_to_one_document_and_cleanup_is_idempotent():
    ui = UiQueue()
    app = AppHandle(lambda *_: None, _submit=ui.submit)
    host = SimpleNamespace(ui=ui)
    sent, released = [], []
    window = SimpleNamespace(label="main", app=host, send=sent.append)
    authority = Authority.parse(b"""
[[capabilities]]
windows = ["main"]
platforms = ["windows"]
origin = "app"
[[capabilities.grants]]
permission = "test:listen"
allow = ["restore"]
""")
    with Runtime() as runtime:
        for index in range(100):
            session = window.session = Session(
                "brownfield", "window", Peer("main", "windows", "app"), authority, [], {},
                {"test.changed": Topic("test:listen", "action")}, runtime,
                lambda sid: document_handle(window, sid), app,
            )
            session.ready = True
            session.subscriptions["listener"] = ("test.changed", "restore")
            handle = session.window_handle
            registered = handle.on_close(lambda: released.append(index))
            thread = handle.run_on_ui(get_ident)
            data = {"action": "restore"}
            delivery = handle.emit("test.changed", data)
            data["action"] = "private"
            denied = handle.emit("test.changed", data)
            app_thread = app.run_on_ui(get_ident)
            ui.drain()
            registered.result()
            assert thread.result() == app_thread.result() == get_ident()
            assert delivery.result() == 1 and denied.result() == 0
            assert sent[-1]["payload"]["action"] == "restore"
            assert sent[-1]["session"] == session.id
            pending = handle.run_on_ui(lambda: pytest.fail("retired document ran UI callback"))
            session.close()
            session.close()
            ui.drain()
            with pytest.raises(RuntimeError, match="closed"):
                pending.result()
            assert not session.subscriptions and not session.unacknowledged_events
        assert len(sent) == 100 and released == list(range(100))
    ui.close()
    with pytest.raises(RuntimeError, match="closed"):
        app.run_on_ui(get_ident).result()


def test_cleanup_uses_reverse_order_and_survives_plugin_exception():
    seen = []
    with Runtime() as runtime:
        session = Session("brownfield", "id", Peer("main", "windows", "app"),
                          Authority(()), [], {}, {}, runtime)
        session.on_close(lambda: seen.append(1))
        session.on_close(lambda: 1 / 0)
        session.on_close(lambda: seen.append(2))
        session.close()
        assert seen == [2, 1]
        with pytest.raises(RuntimeError):
            session.on_close(lambda: None)
