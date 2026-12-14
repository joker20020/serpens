"""Loopback-only network fixtures. No external service is contacted."""

from base64 import b64decode
from concurrent.futures import Future, CancelledError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from types import SimpleNamespace

import pytest

from serpens import AppPaths, CommandContext
from serpens.extensions.network import HTTP, Transfer, WebSocket


class Owner:
    def __init__(self):
        self.events = []
        self.cleanup = []

    def emit(self, name, payload):
        self.events.append((name, payload))

    def on_close(self, callback):
        self.cleanup.append(callback)
        done = Future()
        done.set_result(None)
        return done


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setattr(AppPaths, "app_data_dir", lambda _: tmp_path / "data")
    return SimpleNamespace(root=tmp_path, package_id="example", plugin_options={})


def test_redirect_upload_and_cancel(config):
    payloads = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/moved":
                self.send_response(302)
                self.send_header("Location", "/file")
                self.end_headers()
            else:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"hello")

        def do_POST(self):
            payloads.append(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"received")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, args=(.05,), daemon=True)
    thread.start()
    try:
        root = f"http://127.0.0.1:{server.server_port}"
        http = HTTP("http", config)
        http.options["resources"] = {"moved": {"url": root + "/moved"}}
        assert http.call("get", "moved")["code"] == "REDIRECT_DENIED"
        http.options["resources"]["moved"]["redirects"] = [root + "/file"]
        assert http.call("get", "moved")["value"]["text"] == "hello"
        transfer = Transfer("upload", config)
        transfer.options["resources"] = {"test": {"url": root + "/file"}}
        owner = Owner()
        ctx = CommandContext(window=owner)
        assert transfer.call("upload", "test", context=ctx, data="SGk=")["value"]["bytes"] == 2
        assert payloads == [b"Hi"]
        assert owner.events[0][1]["value"] == {"done": 2, "total": 2}
        owner.emit = lambda *_: ctx._cancelled.set()
        with pytest.raises(CancelledError):
            transfer.call("download", "test", context=ctx)
        assert not (transfer.directory("test") / "incoming.bin").exists()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_websocket_lifetime(config):
    pytest.importorskip("websocket")
    server = pytest.importorskip("websockets.sync.server")

    def echo(connection):
        for message in connection:
            connection.send(message)

    with server.serve(echo, "127.0.0.1", 0) as listener:
        thread = Thread(target=listener.serve_forever, daemon=True)
        thread.start()
        scope = "demo"
        owner = Owner()
        ctx = CommandContext(window=owner)
        service = WebSocket("websocket", config)
        port = listener.socket.getsockname()[1]
        service.options["resources"] = {scope: {"url": f"ws://127.0.0.1:{port}/"}}
        try:
            for attempt in range(2):
                assert service.call("connect", scope, context=ctx)["ok"]
                assert service.call("send", scope, context=ctx, text="test")["ok"]
                assert service.call("receive", scope, context=CommandContext(window=Owner()))["code"] == "CLOSED"
                result = service.call("receive", scope, context=ctx)
                assert b64decode(result["value"]["data"]) == b"test"
                assert len(owner.cleanup) == 1
                if attempt == 0:
                    assert service.call("disconnect", scope, context=ctx)["ok"]
                else:
                    owner.cleanup[0]()
                assert not service.live
        finally:
            service.close()
            listener.shutdown()
            thread.join(timeout=2)
