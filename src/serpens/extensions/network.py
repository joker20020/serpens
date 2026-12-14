"""Named HTTP transfers, per-document WebSockets, and ephemeral loopback assets."""

from base64 import b64decode, b64encode
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import http.client
import mimetypes
from threading import Thread
from urllib.parse import urlsplit, urljoin

from .base import Service, Refused, atomic, child


def endpoint(url, websocket=False):
    if not isinstance(url, str) or "\\" in url or any(c.isspace() or ord(c) < 32 for c in url):
        raise Refused("BAD_ENDPOINT")
    parsed = urlsplit(url)
    if not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.fragment:
        raise Refused("BAD_ENDPOINT")
    if parsed.scheme != ("wss" if websocket else "https"):
        if parsed.hostname not in {"127.0.0.1", "::1"} or parsed.scheme != ("ws" if websocket else "http"):
            raise Refused("BAD_ENDPOINT")
    return parsed


def transfer(spec, ctx, body=None, *, limit=40960, progress=None):
    url = spec["url"]
    for _ in range(4):
        parsed = endpoint(url)
        factory = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        client = factory(parsed.hostname, parsed.port, timeout=5)
        try:
            path = (parsed.path or "/") + ("?" + parsed.query if parsed.query else "")
            client.putrequest("POST" if body is not None else "GET", path)
            if body is not None:
                client.putheader("Content-Length", str(len(body)))
                client.putheader("Content-Type", spec.get("type", "application/octet-stream"))
            ctx.check_cancelled()
            client.endheaders()
            if body is not None:
                for index in range(0, len(body), 65536):
                    ctx.check_cancelled()
                    block = body[index:index + 65536]
                    client.send(block)
                    if progress:
                        progress(index + len(block), len(body))
            response = client.getresponse()
            if response.status in (301, 302, 303, 307, 308):
                url = urljoin(url, response.getheader("Location", ""))
                if body is not None or url not in spec.get("redirects", []):
                    raise Refused("REDIRECT_DENIED")
                continue
            raw = bytearray()
            while True:
                ctx.check_cancelled()
                block = response.read(65536)
                if not block:
                    break
                raw.extend(block)
                if len(raw) > limit:
                    raise Refused("TOO_LARGE")
                if progress and body is None:
                    progress(len(raw), int(response.getheader("Content-Length", "0")))
            ctx.check_cancelled()
            return response.status, bytes(raw)
        except http.client.HTTPException:
            raise Refused("HTTP_ERROR") from None
        finally:
            client.close()
    raise Refused("REDIRECT_LIMIT")


class HTTP(Service):
    def get(self, scope, ctx):
        status, raw = transfer(self.setting(scope), ctx)
        return {"status": status, "text": raw.decode()}

    def post(self, scope, ctx, body):
        if not isinstance(body, str):
            raise Refused("INVALID_ARGUMENT")
        status, raw = transfer(self.setting(scope), ctx, body.encode())
        return {"status": status, "text": raw.decode()}


class Transfer(Service):
    def _progress(self, scope, ctx):
        def report(done, total):
            if ctx.window:
                ctx.window.emit("upload.progress", {"scope": scope, "value": {"done": done, "total": total}})
        return report

    def upload(self, scope, ctx, data=None):
        spec = self.setting(scope)
        if data is None:
            with (self.directory(scope) / "outgoing.bin").open("rb") as source:
                body = source.read(8 * 1024**2 + 1)
        else:
            body = b64decode(data, validate=True)
        if len(body) > 8 * 1024**2:
            raise Refused("TOO_LARGE")
        status, _ = transfer(spec, ctx, body, progress=self._progress(scope, ctx))
        return {"status": status, "bytes": len(body)}

    def download(self, scope, ctx):
        status, raw = transfer(self.setting(scope), ctx, limit=8 * 1024**2, progress=self._progress(scope, ctx))
        if 200 <= status < 300:
            ctx.check_cancelled()
            atomic(self.directory(scope) / "incoming.bin", raw)
        return {"status": status, "bytes": len(raw)}


class DocumentService(Service):
    def __init__(self, name, config):
        super().__init__(name, config)
        self.live = {}

    def attach(self, scope, ctx, resource):
        key = (ctx.window, scope)
        try:
            with self._mutex:
                if not ctx.window or self.closed or len(self.live) >= 16 or key in self.live:
                    raise Refused("BUSY")
                self.live[key] = resource
            self.on_document_close(ctx.window, self.release_document)
            ctx.check_cancelled()
        except BaseException:
            with self._mutex:
                if self.live.get(key) is resource:
                    del self.live[key]
            self.dispose(resource)
            raise

    def release_document(self, window):
        with self._mutex:
            entries = [(k, v) for k, v in self.live.items() if k[0] is window]
        for key, resource in entries:
            self.release(key, resource)

    def release(self, key, expected=None):
        with self._mutex:
            if key not in self.live or expected is not None and self.live[key] is not expected:
                return
            resource = self.live.pop(key)
        self.dispose(resource)

    def close(self):
        with self._mutex:
            super().close()
            keys = list(self.live)
        for key in keys:
            self.release(key)


class WebSocket(DocumentService):
    def connect(self, scope, ctx):
        import websocket

        url = self.setting(scope)["url"]
        endpoint(url, websocket=True)
        try:
            socket = websocket.create_connection(url, timeout=5, redirect_limit=0)
        except websocket.WebSocketException:
            raise Refused("CONNECT_FAILED") from None
        if socket.getstatus() != 101:
            socket.close()
            raise Refused("CONNECT_FAILED")
        self.attach(scope, ctx, socket)
        return {}

    def _socket(self, scope, ctx):
        with self._mutex:
            socket = self.live.get((ctx.window, scope))
        if socket is None:
            raise Refused("CLOSED")
        return socket

    def send(self, scope, ctx, text):
        if not isinstance(text, str):
            raise Refused("INVALID_ARGUMENT")
        return {"bytes": self._socket(scope, ctx).send(text)}

    def receive(self, scope, ctx):
        import websocket

        socket = self._socket(scope, ctx)
        try:
            opcode, data = socket.recv_data()
        except websocket.WebSocketTimeoutException:
            raise Refused("TIMEOUT") from None
        except websocket.WebSocketException:
            self.release((ctx.window, scope), socket)
            raise Refused("CLOSED") from None
        if opcode == websocket.ABNF.OPCODE_CLOSE:
            self.release((ctx.window, scope), socket)
            raise Refused("CLOSED")
        if len(data) > 40960:
            raise Refused("TOO_LARGE")
        return {"data": b64encode(data).decode(), "binary": opcode == websocket.ABNF.OPCODE_BINARY}

    def disconnect(self, scope, ctx):
        self.release((ctx.window, scope))
        return {}

    @staticmethod
    def dispose(socket):
        socket.close(timeout=0.2)


class Localhost(DocumentService):
    def start(self, scope, ctx):
        spec = self.setting(scope)
        files = {url: child(self.config.root, path) for url, path in spec["files"].items()}
        if not files or not all(url.startswith("/") and path.is_file() for url, path in files.items()):
            raise Refused("MISSING_ASSET")

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.headers.get("Host") != "127.0.0.1:" + str(self.server.server_port):
                    self.send_error(403)
                    return
                file = files.get(self.path)
                if file is None:
                    self.send_error(404)
                    return
                with file.open("rb") as source:
                    body = source.read(8 * 1024**2 + 1)
                if len(body) > 8 * 1024**2:
                    self.send_error(413)
                    return
                self.send_response(200)
                self.send_header("Content-Type", mimetypes.guess_type(file.name)[0] or "application/octet-stream")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        self.attach(scope, ctx, server)
        return {"origin": f"http://127.0.0.1:{server.server_port}"}

    def stop(self, scope, ctx):
        self.release((ctx.window, scope))
        return {}

    @staticmethod
    def dispose(server):
        server.shutdown()
        server.server_close()
