"""Shared WebKit resource policy, isolated script-world handshake and session queue."""

from dataclasses import replace
from collections import deque
from pathlib import Path
from threading import Event
import time
import base64
import json
import mimetypes
import secrets
from urllib.parse import unquote, urlsplit

from serpens.app import AppHandle, UiQueue, document_handle
from .webkit_controls import tick
from serpens.config import DEFAULT_STARTUP_TIMEOUT_MS, ProjectConfig
from serpens.ipc.authority import Authority, Peer
from serpens.ipc.protocol import MAX_MESSAGE_BYTES, Session


SCHEME = "serpens"
HOST_WORLD = "serpens-host"


def webkit_resource(self, uri, web_view):
    source = urlsplit(uri)
    path = unquote(source.path).removeprefix("/")
    root = {self.origins.app_host: self.assets / self.mode, self.origins.sdk_host: self.assets / "sdk"}.get(source.netloc)
    headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    if source.netloc == self.origins.isolation_host and self.mode == "isolation":
        window = next((item for item in self.windows.values() if item.view == web_view), None)
        if window is not None and window.frame_uri is not None:
            if uri == window.frame_uri and not window.frame_served:
                window.frame_served = True
                root = self.config.isolation_dir
            elif path != "index.html":
                root = self.config.isolation_dir
        headers["Content-Security-Policy"] = (
            f"frame-ancestors {self.origins.app}; default-src 'none'; script-src 'self'; "
            "base-uri 'none'; form-action 'none'"
        )
    if source.netloc == self.origins.app_host:
        frames = self.origins.isolation if self.mode == "isolation" else "'none'"
        headers["Content-Security-Policy"] = f"frame-ancestors 'none'; frame-src {frames}; base-uri 'none'"
    if source.netloc == self.origins.sdk_host:
        headers["Access-Control-Allow-Origin"] = self.origins.app
    try:
        if root is None or not path or "\\" in path or "\x00" in path:
            raise FileNotFoundError
        root = root.resolve(strict=True)
        asset = (root / path).resolve(strict=True)
        if not root.is_relative_to(self.assets) or not asset.is_relative_to(root):
            raise FileNotFoundError
        data = asset.read_bytes()
        mime = {
            ".html": "text/html", ".css": "text/css",
            ".js": "text/javascript", ".mjs": "text/javascript",
        }.get(asset.suffix.lower()) or mimetypes.guess_type(asset.name)[0] or "application/octet-stream"
        if mime.startswith("text/"):
            data = self.config.render_asset(data, self.origins)
        status = 200
    except (OSError, ValueError):
        data, mime, status = b"Resource unavailable", "text/plain", 404
    return data, mime, status, headers


class WebKitHost:
    def __init__(self, assets: Path, profile: Path, mode: str | None = None,
                 *, commands, topics, plugins=None, visible=False, trace_limit=None, tray_items=None):
        self.config = ProjectConfig.load(assets, mode=mode)
        self.mode = self.config.mode
        self.origins = replace(self.config.origins, scheme=SCHEME)
        self.assets = self.config.root
        self.profile = profile.resolve()
        self.commands = dict(commands)
        self.topics = dict(topics)
        self.plugins = plugins
        self.tray_items = dict(tray_items or {})
        self.authority = plugins.authority if plugins is not None else Authority.load(
            self.config.authority,
            permissions={entry.permission for entry in (*self.commands.values(), *self.topics.values())},
            windows=set(self.config.windows),
        )
        self.ui = UiQueue(self.config.runtime.ui_queue_capacity)
        self.quit_requested = Event()
        self.handle = AppHandle(
            lambda topic, payload: self.ui.submit(lambda: self.emit(topic, payload)),
            self.quit_requested.set, self.ui.submit,
        )
        self.visible = visible
        self.windows = {}
        self.trace = [] if trace_limit is None else deque(maxlen=trace_limit)
        self.error = None
        self.engine_version = None
        self.actual_desktop = None
        self.window_icon = None
        self.runtime = None
        self.context = self.network = None

    def __exit__(self, *_):
        self.ui.close()
        try:
            for window in reversed(tuple(self.windows.values())):
                window.close()
            self.windows.clear()
        finally:
            self.network = self.context = None
            if self.runtime is not None:
                self.runtime.close()

    def notify_plugins(self, hook, *args):
        return self.plugins is None or self.plugins.notify(hook, *args)

    def wait(self, condition, what, timeout=DEFAULT_STARTUP_TIMEOUT_MS / 1000):
        deadline = time.monotonic() + timeout if timeout is not None else None
        while True:
            self.pump()
            self.ui.drain()
            for window in tuple(self.windows.values()):
                if getattr(window, "parent", None) and window.parent not in self.windows:
                    window.close()
                else:
                    tick(window)
            if getattr(self, 'activation', None) is not None:
                self.activation.pump(self)
            sessions = {window.session.id: window for window in self.windows.values() if window.session}
            for completion in self.runtime.drain():
                window = sessions.get(completion.key[0])
                if window is not None and window.session is not None:
                    message = window.session.complete(completion)
                    if message is not None:
                        window.send(message)
            if self.error is not None:
                raise self.error
            if condition():
                return
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError(f"Timed out waiting for {what} ({self.mode})")
            time.sleep(self.config.runtime.ui_idle_ms / 1000)

    def serve(self):
        self.wait(lambda: self.quit_requested.is_set() or not (self.windows.keys() - {self.config.tray.menu_window}),
                  "application exit", timeout=None)

    def emit(self, topic, payload):
        count = 0
        for window in self.windows.values():
            if window.ready:
                events = window.session.events(topic, payload)
                for event in events:
                    if not window.send(event):
                        break
                    count += 1
        return count


class WebKitSession:
    pending_close = None

    def intercept_close(self):
        if self.pending_close:
            return True
        if self.ready:
            token = secrets.token_hex(12)
            if self.session.system_event("close-requested", {"id": token}):
                self.pending_close = token, time.monotonic() + 2
                return True
        return False

    def handle(self, session_id):
        return document_handle(self, session_id)

    def begin_session(self):
        from .webkit_menu import inherit
        inherit(self)
        self.session = Session(
            self.app.mode, self.identity, Peer(self.label, self.platform, "app"),
            self.app.authority, self.app.trace, self.app.commands, self.app.topics, self.app.runtime,
            self.handle, self.app.handle, sender=self.send,
        )
        self.token = secrets.token_hex(32)
        if self.session.channel:
            self.frame_uri = f"{self.origins.frame_url}?document={secrets.token_hex(32)}"
        else:
            self.send(self.session.message("bootstrap"))
        args = json.dumps([self.session.id, self.token, self.frame_uri])
        session = self.session

        def started(value):
            if self.session is session and value is not True:
                self.revoke_session()
                self.app.error = RuntimeError("WebKit document bridge did not start")

        self.execute(f"window.serpensStart?.(...{args})", started, world=HOST_WORLD, session=session)

    def receive_packet(self, raw, context, reply):
        if len(raw.encode()) > 2 * MAX_MESSAGE_BYTES:
            return False
        try:
            packet = json.loads(raw)
        except (ValueError, RecursionError):
            return False
        if not isinstance(packet, list) or len(packet) != 3:
            return False
        kind, token, body = packet
        if kind == "frame_claim":
            if (self.frame_uri is not None and self.frame_served
                    and not self.frame_claim and not self.frame_initialized
                    and isinstance(body, list) and len(body) == 2 and body[0] == self.frame_uri
                    and isinstance(body[1], str) and len(body[1]) == 64):
                self.frame_claim = (body[1], context, reply)
                self.initialize_frame()
                return True
            return False
        if token != self.token:
            return False
        if (kind == "frame_confirm" and self.frame_uri is not None and self.frame_confirmation is None
                and isinstance(body, str) and len(body) == 64):
            self.frame_confirmation = body
            self.initialize_frame()
        elif kind == "revoke":
            self.revoke_session()
        elif kind == "receive" and isinstance(body, str):
            return self.hold_receive(body, context, reply)
        elif kind == "send" and isinstance(body, str):
            ready = self.session.ready
            response = self.session.receive(body)
            if response is not None:
                self.send(response)
            if not ready and self.ready:
                self.app.notify_plugins("document_ready", self.label)
                self.session.system_event("window-created", {"label": self.label})
                self.session.system_event("webview-created", {"label": self.label})
        return True

    def initialize_frame(self):
        # The reply belongs to the frame document. The private top-level script
        # matches its probe against the WindowProxy of the iframe it created.
        if self.frame_claim is None or self.frame_claim[0] != self.frame_confirmation:
            return
        _, context, reply = self.frame_claim
        self.frame_claim = None
        self.frame_initialized = True
        channel = self.session.channel
        key = base64.b64encode(channel.key).decode("ascii")
        self.reply(context, reply, [key, channel.session, channel.window])
        self.session.record("native", "policy_started")

    def hold_receive(self, raw, context, reply):
        session = self.session
        try:
            if len(raw.encode()) > MAX_MESSAGE_BYTES:
                raise ValueError
            request = json.loads(raw)
            if not isinstance(request, dict):
                raise ValueError
            if session.channel is not None:
                request = session.channel.open(request)
            if request != {"v": 1, "type": "receive", "session": session.id} or type(request["v"]) is not int:
                raise ValueError
        except (ValueError, RecursionError):
            session.record("envelope_rejected", "receive")
            return False
        if self.pending_receive is not None:
            reply.return_error_message("A receive is already pending")
            return True
        self.pending_receive = (context, reply)
        self.flush()
        return True

    def send(self, message):
        if len(self.outbox) >= self.app.config.runtime.linux_outbox_capacity:
            self.session.record("native", "output_queue_full")
            self.revoke_session()
            return False
        self.outbox.append(message)
        self.session.record("queued_for_page", message["type"], message.get("id"))
        self.flush()
        return True

    def flush(self):
        if self.pending_receive is not None and self.outbox:
            context, reply = self.pending_receive
            self.pending_receive = None
            self.reply(context, reply, self.outbox.popleft())

    def revoke_session(self):
        if hasattr(self, "file_drop"):
            self.file_drop.reset()
            if self.closed:
                if self.platform == "linux":
                    self.file_drop.close()
                else:
                    self.view.unregisterDraggedTypes()
                    self.view.serpens_drop = None
                del self.file_drop
        if hasattr(self, "menus"):
            self.menus.close()
        self.pending_close = None
        self._state = None
        if self.session is not None:
            if self.closed and self.ready:
                self.session.system_event("destroyed", {"label": self.label})
            self.session.close()
            self.session = None
        if self.pending_receive is not None:
            self.pending_receive[1].return_error_message("The document is closed")
            self.pending_receive = None
        if self.frame_claim is not None:
            self.frame_claim[2].return_error_message("The document is closed")
            self.frame_claim = None
        self.outbox.clear()
        self.token = self.frame_uri = self.frame_confirmation = None
        self.frame_served = False
        self.frame_initialized = False
