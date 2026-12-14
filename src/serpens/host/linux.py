"""GTK 4 and WebKitGTK 6.0 host for Ubuntu desktop sessions."""

from collections import deque
import json
from pathlib import Path
import secrets
from urllib.parse import urlsplit

from serpens.app import run_tray_action, show_tray_window, tray_menu
from serpens.runtime import Runtime

from .linux_tray import StatusNotifierItem
from .webkit import HOST_WORLD, SCHEME, WebKitHost, WebKitSession, webkit_resource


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


class LinuxApp(WebKitHost):
    launcher_bus = None

    def __exit__(self, *args):
        try:
            super().__exit__(*args)
        finally:
            if self.launcher_bus is not None and not self.launcher_bus.is_closed():
                from .webkit_controls import _launcher_update
                try:
                    _launcher_update(self, "set-badge-count", None)
                    _launcher_update(self, "set-progress-bar", {"state": "none", "progress": 0})
                except self.GLib.Error:
                    pass  # The desktop session may already be shutting down.
            self.launcher_bus = None

    def pump(self):
        context = self.GLib.MainContext.default()
        for _ in range(self.config.runtime.ui_batch_size):
            if not context.pending():
                break
            context.iteration(False)

    def __enter__(self):
        Gdk, self.Gio, self.GLib, self.Gtk, self.JSC, self.Soup, self.WebKit = _load_gtk()
        self.Gdk = Gdk
        self.engine_version = _engine_version(self.WebKit)
        self.actual_desktop = _desktop(Gdk) if self.Gtk.init_check() else None
        if self.actual_desktop is None:
            raise RuntimeError("GTK could not open a Wayland or X11 display")
        if self.actual_desktop == "wayland":
            # Load the Wayland type before GTK returns the first surface. PyGObject
            # caches its wrapper even for a window that does not have an icon.
            import gi
            gi.require_version("GdkWayland", "4.0")
            from gi.repository import GdkWayland
            self.wayland_toplevel = GdkWayland.WaylandToplevel
        else:
            import gi
            gi.require_version("GdkX11", "4.0")
            from gi.repository import GdkX11
            self.x11_surface = GdkX11.X11Surface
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
                if label in getattr(self.config, "deferred_windows", ()):
                    continue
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

    def serve_resource(self, request, *_):
        uri = request.get_uri()
        data, mime, status, headers = webkit_resource(self, uri, request.get_web_view())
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


class Window(WebKitSession):
    platform = "linux"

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
        from .webkit_drop import attach_gtk
        attach_gtk(self)
        if getattr(app, "devtools", False):
            self.view.get_settings().set_enable_developer_extras(True)
        self.listen(self.view, "decide-policy", self.decide_policy, True)
        self.listen(self.view, "load-changed", self.load_changed)
        self.listen(self.view, "web-process-terminated", self.renderer_failed)
        self.listen(self.view, "permission-request", self.deny_permission, True)
        self.listen(self.view, "context-menu", lambda *_: True, True)
        self.is_menu = label == app.config.tray.menu_window
        width, height, decorations = app.config.window_geometry(label)
        self.widget = app.Gtk.Window(title=app.config.window_title(label), default_width=width, default_height=height)
        self.widget.set_decorated(decorations)
        if self.is_menu:
            self.widget.set_resizable(False)
            self.listen(self.widget, "notify::is-active", self.menu_focus_changed)
        self.root_box = app.Gtk.Box.new(app.Gtk.Orientation.VERTICAL, 0)
        self.view.set_vexpand(True)
        if app.config.deferred_windows:
            self.stack = app.Gtk.Overlay.new()
            self.stack.set_vexpand(True)
            self.stack.set_child(self.view)
            self.root_box.append(self.stack)
        else:
            self.root_box.append(self.view)
        self.widget.set_child(self.root_box)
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
        if self.app.visible and not self.is_menu and not getattr(self, "embedded", False):
            self.widget.present()
        self.view.load_uri(self.origins.app_url)

    def menu_focus_changed(self, widget, *_):
        if not widget.is_active():
            widget.set_visible(False)

    def present_menu(self, x, y):
        # The compositor chooses placement on Wayland.
        self.widget.present()
        return True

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
            popup=lambda: show_tray_window(self.app),
            menu=tray_menu(self), timeout_ms=config.runtime.tray_registration_timeout_ms,
        )
        self.tray.start()

    def close_tray(self):
        if self.tray is not None:
            tray, self.tray = self.tray, None
            tray.close()

    def activate(self):
        self.restore_from_tray()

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
        # The window's Wayland toplevel exists after GTK's default map handler.
        self.app.wayland_toplevel.set_application_id(widget.get_surface(), self.app.config.package_id)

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
            self.begin_session()

    def renderer_failed(self, *_):
        self.committed = False
        self.revoke_session()

    @staticmethod
    def deny_permission(_, request):
        request.deny()
        return True

    def control(self, action, value):
        if getattr(self, "embedded", False):
            return self.child_view.control(action, value)
        widget = self.widget
        if action == "tray":
            return run_tray_action(self, value)
        if action == "set-title":
            return widget.set_title(value)
        if action == "set-decorations":
            return widget.set_decorated(value)
        if action == "minimize":
            if self.app.config.minimize_to_tray and self.label == self.app.config.windows[0]:
                return self.minimize_to_tray()
            return widget.minimize()
        if action in {"show", "set-focus", "unminimize"}:
            self.close_tray()
            widget.unminimize()
            return widget.present()
        if action == "start-dragging":
            surface = widget.get_surface()
            pointer = widget.get_display().get_default_seat().get_pointer()
            if surface and pointer:
                over, x, y, modifiers = surface.get_device_position(pointer)
                if over and modifiers & self.app.Gdk.ModifierType.BUTTON1_MASK:
                    surface.begin_move(pointer, 1, x, y, self.app.Gdk.CURRENT_TIME)
            return
        if action == "toggle-maximize":
            action = "unmaximize" if widget.is_maximized() else "maximize"
        return {
            "title": widget.get_title, "is-decorated": widget.get_decorated,
            "is-maximized": widget.is_maximized, "maximize": widget.maximize,
            "unmaximize": widget.unmaximize, "hide": lambda: widget.set_visible(False),
            "is-visible": widget.get_visible, "close": widget.close,
        }[action]()

    def receive(self, _, value, reply):
        if self.session is None or self.view.get_uri() != self.origins.app_url or not value.is_string():
            return False
        raw = value.to_string()
        return self.receive_packet(raw, value.get_context(), reply)

    def reply(self, context, reply, payload):
        reply.return_value(self.app.JSC.Value.new_string(context, json.dumps(payload, ensure_ascii=True)))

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

    def close(self, *signal):
        if self.closed or (signal and self.intercept_close()):
            return True
        self.closed = True
        from .webkit_children import close_children
        close_children(self)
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
