"""GTK 4 and WebKitGTK 6.0 host for Ubuntu desktop sessions."""

import base64
from collections import deque
from dataclasses import replace
import json
import mimetypes
from pathlib import Path
import secrets
from threading import Event
import time
from urllib.parse import unquote, urlsplit

from serpens.app import AppHandle, UiQueue, WindowHandle
from serpens.config import DEFAULT_STARTUP_TIMEOUT_MS, ProjectConfig
from serpens.ipc.authority import Authority, Peer
from serpens.ipc.protocol import MAX_MESSAGE_BYTES, Session
from serpens.runtime import Runtime

from .linux_tray import StatusNotifierItem


SCHEME = "serpens"
HOST_WORLD = "serpens-host"


def _load_gtk():
    import gi

    gi.require_versions({"Gdk": "4.0", "Gtk": "4.0", "JavaScriptCore": "6.0",
                         "Soup": "3.0", "WebKit": "6.0"})
    from gi.repository import Gdk, Gio, GLib, Gtk, JavaScriptCore, Soup, WebKit

    return Gdk, Gio, GLib, Gtk, JavaScriptCore, Soup, WebKit


def _desktop(Gdk):
    display = Gdk.Display.get_default()
    if display is not None:
        return {"GdkWaylandDisplay": "wayland", "GdkX11Display": "x11"}.get(display.__gtype__.name)
    return None


def _engine_version(WebKit):
    return ".".join(map(str, (WebKit.get_major_version(), WebKit.get_minor_version(),
                              WebKit.get_micro_version())))


def engine_info():
    Gdk, _, _, Gtk, _, _, WebKit = _load_gtk()
    return _engine_version(WebKit), _desktop(Gdk) if Gtk.init_check() else None


class LinuxApp:
    def __init__(self, assets: Path, profile: Path, mode: str | None = None,
                 *, commands, topics, plugins=None, visible=False, trace_limit=None):
        self.config = ProjectConfig.load(assets, mode=mode)
        self.mode = self.config.mode
        self.origins = replace(self.config.origins, scheme=SCHEME)
        self.assets = self.config.root
        self.profile = profile.resolve()
        self.commands = dict(commands)
        self.topics = dict(topics)
        self.plugins = plugins
        self.authority = plugins.authority if plugins is not None else Authority.load(
            self.config.authority,
            permissions={entry.permission for entry in (*self.commands.values(), *self.topics.values())},
            windows=set(self.config.windows),
        )
        self.ui = UiQueue(self.config.runtime.ui_queue_capacity)
        self.quit_requested = Event()
        self.handle = AppHandle(
            lambda topic, payload: self.ui.submit(lambda: self.emit(topic, payload)),
            self.quit_requested.set,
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

    def __enter__(self):
        Gdk, self.Gio, self.GLib, self.Gtk, self.JSC, self.Soup, self.WebKit = _load_gtk()
        self.engine_version = _engine_version(self.WebKit)
        self.actual_desktop = _desktop(Gdk) if self.Gtk.init_check() else None
        if self.actual_desktop is None:
            raise RuntimeError("GTK could not open a Wayland or X11 display")
        if self.mode == "isolation" and not all(
            (self.config.isolation_dir / name).is_file() for name in ("index.html", "frame.js")
        ):
            raise FileNotFoundError("Isolation assets are missing")
        self.bridge = Path(__file__).with_name("linux_bridge.js").read_text(encoding="utf-8")
        try:
            if self.actual_desktop == "x11" and self.config.linux_icon is not None:
                try:
                    self.window_icon = Gdk.Texture.new_from_filename(str(self.config.linux_icon))
                except self.GLib.Error as error:
                    raise ValueError(f"Could not load app.icon.linux: {error.message}") from error
            self.runtime = Runtime(settings=self.config.runtime)
            self.context = self.WebKit.WebContext.new()
            self.context.register_uri_scheme(SCHEME, self.serve_resource)
            security = self.context.get_security_manager()
            security.register_uri_scheme_as_secure(SCHEME)
            security.register_uri_scheme_as_cors_enabled(SCHEME)
            self.profile.mkdir(parents=True, exist_ok=True)
            self.network = self.WebKit.NetworkSession.new(
                str(self.profile / "data"), str(self.profile / "cache"),
            )
            for label in self.config.windows:
                self.windows[label] = Window(self, label)
                self.notify_plugins("window_created", label)
            for window in self.windows.values():
                window.start()
            self.wait(lambda: all(window.ready for window in self.windows.values()),
                      "document handshake", timeout=self.config.startup_timeout_ms / 1000)
            return self
        except BaseException:
            self.__exit__()
            raise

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
        context = self.GLib.MainContext.default()
        while True:
            for _ in range(self.config.runtime.ui_batch_size):
                if not context.pending():
                    break
                context.iteration(False)
            self.ui.drain()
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
        self.wait(lambda: self.quit_requested.is_set() or not self.windows, "application exit", timeout=None)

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

    def serve_resource(self, request, *_):
        uri = request.get_uri()
        source = urlsplit(uri)
        path = unquote(source.path).removeprefix("/")
        root = {self.origins.app_host: self.assets / self.mode, self.origins.sdk_host: self.assets / "sdk"}.get(source.netloc)
        headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
        if source.netloc == self.origins.isolation_host and self.mode == "isolation":
            window = next((item for item in self.windows.values() if item.view == request.get_web_view()), None)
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
        stream = self.Gio.MemoryInputStream.new_from_bytes(self.GLib.Bytes.new(data))
        response = self.WebKit.URISchemeResponse.new(stream, len(data))
        response.set_status(status, None)
        response.set_content_type(mime)
        response_headers = self.Soup.MessageHeaders.new(self.Soup.MessageHeadersType.RESPONSE)
        response_headers.append("Content-Type", mime)
        for name, value in headers.items():
            response_headers.append(name, value)
        response.set_http_headers(response_headers)
        request.finish_with_response(response)


class Window:
    def __init__(self, app, label):
        self.app = app
        self.origins = app.origins
        self.label = label
        self.identity = secrets.token_hex(16)
        self.session = None
        self.token = None
        self.frame_uri = None
        self.frame_served = False
        self.frame_confirmation = None
        self.frame_claim = None
        self.frame_initialized = False
        self.pending_receive = None
        self.outbox = deque()
        self.committed = False
        self.closed = False
        self.events = []
        self.tray = None
        self.minimize_button = None
        self.manager = app.WebKit.UserContentManager.new()
        self.listen(self.manager, "script-message-with-reply-received::serpens", self.receive, True)
        if not self.manager.register_script_message_handler_with_reply("serpens", HOST_WORLD):
            raise RuntimeError("Failed to register the WebKitGTK message handler")
        for world in (None, HOST_WORLD):
            arguments = json.dumps({
                "appUrl": self.origins.app_url, "appOrigin": self.origins.app, "frameUrl": self.origins.frame_url,
                "frameOrigin": self.origins.isolation, "hostWorld": world is not None,
            })
            source = f"{app.bridge}({arguments});"
            parameters = (
                source, app.WebKit.UserContentInjectedFrames.ALL_FRAMES,
                app.WebKit.UserScriptInjectionTime.START,
            )
            script = (app.WebKit.UserScript.new(*parameters, None, None) if world is None else
                      app.WebKit.UserScript.new_for_world(*parameters, world, None, None))
            self.manager.add_script(script)
        self.view = app.WebKit.WebView(
            web_context=app.context, network_session=app.network, user_content_manager=self.manager,
        )
        self.listen(self.view, "decide-policy", self.decide_policy, True)
        self.listen(self.view, "load-changed", self.load_changed)
        self.listen(self.view, "web-process-terminated", self.renderer_failed)
        self.listen(self.view, "permission-request", self.deny_permission, True)
        self.listen(self.view, "context-menu", lambda *_: True, True)
        self.widget = app.Gtk.Window(title=app.config.window_title(label), default_width=app.config.width,
                                     default_height=app.config.height)
        self.widget.set_child(self.view)
        if app.config.minimize_to_tray and label == app.config.windows[0]:
            self.add_tray_minimize_button()
        if app.actual_desktop == "wayland" and app.config.linux_icon is not None:
            self.listen(self.widget, "map", self.set_wayland_application_id)
        elif app.window_icon is not None:
            self.listen(self.widget, "realize", self.set_x11_icon)
        self.listen(self.widget, "close-request", self.close, True)

    @property
    def ready(self):
        return self.session is not None and self.session.ready

    def listen(self, source, signal, handler, failure=None):
        def dispatch(*arguments):
            try:
                return handler(*arguments)
            except Exception as error:
                if self.app.error is None:
                    self.app.error = error
                return failure
        self.events.append((source, source.connect(signal, dispatch)))

    def start(self):
        if self.app.visible:
            self.widget.present()
        self.view.load_uri(self.origins.app_url)

    def add_tray_minimize_button(self):
        header = self.app.Gtk.HeaderBar.new()
        layout = self.widget.get_settings().get_property("gtk-decoration-layout") or ":minimize,maximize,close"
        left, _, right = layout.partition(":")
        left, right = ([item.strip() for item in part.split(",") if item.strip()] for part in (left, right))
        header.set_decoration_layout(":".join(
            ",".join(item for item in side if item != "minimize") for side in (left, right)
        ))
        self.minimize_button = self.app.Gtk.Button.new_from_icon_name("window-minimize-symbolic")
        self.minimize_button.set_tooltip_text("Minimize")
        pack = header.pack_start if "minimize" in left else header.pack_end
        pack(self.minimize_button)
        self.listen(self.minimize_button, "clicked", self.minimize_to_tray)
        self.widget.set_titlebar(header)

    def minimize_to_tray(self, *_):
        if self.closed or self.tray is not None:
            return
        config = self.app.config
        self.tray = StatusNotifierItem(
            self.app.Gio, self.app.GLib, config.package_id, self.widget.get_title(), config.linux_icon,
            hide=self.widget.hide, unavailable=self.tray_unavailable, restore=self.restore_from_tray,
            quit=self.app.handle.quit, timeout_ms=config.runtime.tray_registration_timeout_ms,
        )
        self.tray.start()

    def close_tray(self):
        if self.tray is not None:
            tray, self.tray = self.tray, None
            tray.close()

    def restore_from_tray(self):
        self.close_tray()
        self.widget.present()

    def tray_unavailable(self, was_hidden):
        self.tray = None
        if was_hidden:
            self.widget.present()
        else:
            self.widget.minimize()

    def set_x11_icon(self, widget):
        widget.get_surface().set_icon_list([self.app.window_icon])

    def set_wayland_application_id(self, widget):
        import gi

        gi.require_version("GdkWayland", "4.0")
        from gi.repository import GdkWayland

        # The window's Wayland toplevel exists after GTK's default map handler.
        GdkWayland.WaylandToplevel.set_application_id(widget.get_surface(), self.app.config.package_id)

    def decide_policy(self, _, decision, kind):
        policy = self.app.WebKit.PolicyDecisionType
        if kind == policy.RESPONSE:
            uri = decision.get_request().get_uri()
            if decision.is_main_frame_main_resource() != (uri == self.origins.app_url):
                decision.ignore()
                return True
            return False
        action = decision.get_navigation_action()
        uri = action.get_request().get_uri()
        if kind == policy.NAVIGATION_ACTION:
            if uri == self.origins.app_url and self.app.notify_plugins("on_navigation", self.label, uri):
                decision.use()
                return True
            if self.frame_uri is not None and uri == self.frame_uri and not self.frame_served:
                decision.use()
                return True
        decision.ignore()
        if (action.is_user_gesture() and action.get_navigation_type() == self.app.WebKit.NavigationType.LINK_CLICKED
                and urlsplit(uri).scheme in ("http", "https") and urlsplit(uri).hostname
                not in self.origins.hosts):
            self.app.Gio.AppInfo.launch_default_for_uri_async(uri, None, None, None)
        return True

    def load_changed(self, view, event):
        events = self.app.WebKit.LoadEvent
        if event == events.STARTED:
            self.committed = False
            self.revoke_session()
        elif event == events.COMMITTED:
            self.committed = view.get_uri() == self.origins.app_url
        elif event == events.FINISHED and self.committed and view.get_uri() == self.origins.app_url:
            self.committed = False
            self.session = Session(
                self.app.mode, self.identity, Peer(self.label, "linux", "app"),
                self.app.authority, self.app.trace, self.app.commands, self.app.topics, self.app.runtime,
                self.handle, self.app.handle,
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
                    self.app.error = RuntimeError("WebKitGTK document bridge did not start")

            self.execute(f"window.serpensStart?.(...{args})", started, world=HOST_WORLD, session=session)

    def renderer_failed(self, *_):
        self.committed = False
        self.revoke_session()

    @staticmethod
    def deny_permission(_, request):
        request.deny()
        return True

    def handle(self, session_id):
        def set_title(title):
            def update():
                if self.session is None or self.session.id != session_id or self.closed:
                    raise RuntimeError("Window document is closed")
                self.widget.set_title(title)
            return self.app.ui.submit(update)
        return WindowHandle(self.label, set_title)

    def receive(self, _, value, reply):
        if self.session is None or self.view.get_uri() != self.origins.app_url or not value.is_string():
            return False
        raw = value.to_string()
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
                self.frame_claim = (body[1], value.get_context(), reply)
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
            return self.hold_receive(body, value.get_context(), reply)
        elif kind == "send" and isinstance(body, str):
            ready = self.session.ready
            response = self.session.receive(body)
            if response is not None:
                self.send(response)
            if not ready and self.ready:
                self.app.notify_plugins("document_ready", self.label)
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

    def reply(self, context, reply, payload):
        reply.return_value(self.app.JSC.Value.new_string(context, json.dumps(payload, ensure_ascii=True)))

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
        if self.session is not None:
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

    def execute(self, script, done, *, world=None, asynchronous=False, session=None):
        finish = (self.view.call_async_javascript_function_finish if asynchronous
                  else self.view.evaluate_javascript_finish)

        def completed(_view, result, *_):
            stale = self.closed or (session is not None and self.session is not session)
            try:
                value = finish(result)
                if not stale:
                    encoded = value.to_json(0)
                    done(json.loads(encoded) if encoded is not None else None)
            except Exception as error:
                if not stale:
                    self.app.error = error

        if asynchronous:
            self.view.call_async_javascript_function(script, -1, None, world, None, None, completed, None)
        else:
            self.view.evaluate_javascript(script, -1, world, None, None, completed, None)

    def evaluate(self, expression):
        result = []
        self.execute(expression, result.append)
        self.app.wait(lambda: bool(result), "script completion")
        return result[0]

    def run(self, expression):
        result = []
        self.execute(f"return ({expression});", result.append, asynchronous=True)
        self.app.wait(lambda: bool(result), "page test result")
        return result[0]

    def reload(self):
        previous = self.session
        self.view.reload()
        self.app.wait(lambda: self.ready and self.session is not previous, "reloaded document handshake")

    def close(self, *_):
        if self.closed:
            return True
        self.closed = True
        self.close_tray()
        self.revoke_session()
        for source, handler in reversed(self.events):
            source.disconnect(handler)
        self.events.clear()
        self.manager.unregister_script_message_handler("serpens", HOST_WORLD)
        self.view.stop_loading()
        self.widget.set_child(None)
        self.widget.destroy()
        self.app.windows.pop(self.label, None)
        self.app.notify_plugins("window_closed", self.label)
        return True
