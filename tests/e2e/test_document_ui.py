from test_bridge import EXAMPLE, make_app


def test_document_delivery_and_reload_cleanup(native, tmp_path):
    closed = []
    with native.running(make_app(native, EXAMPLE, tmp_path / "profile", native.mode)) as host:
        main = host.windows["main"]
        assert main.run("await window.test.subscribe('personal')") is True
        previous = main.session.window_handle
        ready = previous.on_close(lambda: closed.append("old"))
        host.wait(ready.done, "document cleanup registration")
        ready.result()
        send = previous.emit("notes.changed", {"collection": "personal"})
        host.wait(send.done, "document event")
        assert send.result() == 1
        assert main.run("await window.test.nextEvent()") == {"collection": "personal"}
        main.reload()
        assert closed == ["old"]
        assert main.run("await window.test.subscribe('personal')") is True
        late = previous.emit("notes.changed", {"collection": "personal"})
        host.wait(late.done, "retired event")
        assert isinstance(late.exception(), RuntimeError)
        assert not main.session.unacknowledged_events
        cleanup = main.session.window_handle.on_close(lambda: closed.append("new"))
        host.wait(cleanup.done, "second document cleanup")
        cleanup.result()
    assert closed == ["old", "new"]
