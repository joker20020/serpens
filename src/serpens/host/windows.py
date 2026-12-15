"""Direct WebView2 adapter for the Windows IPC milestone."""

import base64
from collections import deque
from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
import json
from pathlib import Path
import secrets
import shutil
from tempfile import TemporaryDirectory
from threading import Event
import time
import uuid

from serpens.app import AppHandle, UiQueue, document_handle, run_tray_action, show_tray_window, tray_menu
from serpens.config import DEFAULT_STARTUP_TIMEOUT_MS, ProjectConfig
from serpens.ipc.authority import Authority, Peer
from serpens.ipc.protocol import Session
from serpens.runtime import Runtime

from . import win32
from .win32 import (
    Callback, HRESULT, P, PTR, TOKEN, W, add_ref, api, call, check, client_rect,
    co_initialize, co_uninitialize, create_window, destroy_icon, destroy_window, dispatch_message,
    get_window_data, is_window, load_window_icons, output, peek_message, per_monitor_dpi, query, release,
    set_window_data, set_window_icons, set_window_text, show_window, string, translate_message, window_rect,
)


ICORE3 = "a0d6df20-3b92-416d-aa0c-437a9c727857"
ICORE4 = "20d02d59-6df2-42dc-bd06-f98a694b1302"
IFRAME2 = "7a6a5834-d185-4dbf-b63f-4a9bc43107d4"
GWLP_USERDATA = -21
WM_HOTKEY = 0x0312


class WindowsApp:
    def __init__(self, loader: Path, assets: Path, profile: Path, mode: str | None = None,
                 *, commands, topics, plugins=None, visible=False, trace_limit=None, tray_items=None):
        self.config = ProjectConfig.load(assets, mode=mode)
        self.mode = self.config.mode
        self.origins = self.config.origins
        self.loader = loader.resolve(strict=True)
        self.assets = self.config.root
        self.frame_assets = self.config.isolation_dir
        self._rendered_assets = None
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
        self.activation = None
        self.quit_requested = Event()
        self.handle = AppHandle(
            lambda topic, payload: self.ui.submit(lambda: self.emit(topic, payload)),
            self.quit_requested.set, self.ui.submit,
        )
        self.visible = visible
        self.windows = {}
        self.window_icons = ()
        self.trace = [] if trace_limit is None else deque(maxlen=trace_limit)
        self.callbacks = []
        self.retired_frames = deque()
        self.closing = False
        self.error = None
        self.environment = None
        self.engine_version = None
        self.runtime = None

    def __enter__(self):
        self.assets = self.config.root
        self.frame_assets = self.config.isolation_dir
        self._dpi_context = per_monitor_dpi()
        self._dpi_context.__enter__()
        try:
            return self._start()
        except BaseException:
            self._dpi_context.__exit__(None, None, None)
            raise

    def _start(self):
        check(co_initialize(None, 2))  # COINIT_APARTMENTTHREADED
        try:
            if self.mode == "isolation" and not all(
                (self.frame_assets / name).is_file() for name in ("index.html", "frame.js")
            ):
                raise FileNotFoundError("Isolation assets are missing")
            if self.config.needs_rendering:
                self._prepare_virtual_hosts()
            if self.config.windows_icon is not None:
                self.window_icons = load_window_icons(self.config.windows_icon)
            self.runtime = Runtime(settings=self.config.runtime)
            self.dll = c.WinDLL(str(self.loader))
            create_environment = api(
                self.dll, "CreateCoreWebView2EnvironmentWithOptions", HRESULT, W, W, P, P
            )
            with self.callback(
                "4e8a3389-c9d8-4bd2-b6b5-124fee6cc14d", (HRESULT, P), self.environment_ready
            ) as completion:
                check(create_environment(None, str(self.profile), None, completion))
            self.wait(lambda: self.environment is not None, "WebView2 environment",
                      timeout=self.config.startup_timeout_ms / 1000)
            for label in self.config.windows:
                if label in self.config.deferred_windows:
                    continue
                self.windows[label] = Window(self, label)
                self.notify_plugins("window_created", label)
            for window in self.windows.values():
                window.start()
            self.wait(lambda: all(window.ready for window in self.windows.values()),
                      "document handshake", timeout=self.config.startup_timeout_ms / 1000)
            return self
        except BaseException as error:
            self._close(type(error))
            raise

    def _prepare_virtual_hosts(self):
        # WebView2 maps directories directly. Render one private snapshot per app,
        # shared by its windows, without editing the installed or development files.
        self._rendered_assets = TemporaryDirectory(prefix="serpens-webview-")
        target = Path(self._rendered_assets.name)

        def render_file(source, destination):
            path = Path(source)
            if path.suffix.lower() in {".html", ".js", ".mjs", ".css"}:
                Path(destination).write_bytes(self.config.render_asset(path.read_bytes(), self.origins))
            else:
                shutil.copyfile(source, destination)

        def check_tree(directory, names):
            for name in names:
                path = Path(directory, name)
                if path.is_symlink() or not path.resolve().is_relative_to(self.config.root):
                    raise ValueError(f"Invalid WebView asset path: {path}")
            return ()

        folders = {self.mode: self.assets / self.mode, "sdk": self.assets / "sdk"}
        if self.mode == "isolation":
            folders["frame"] = self.frame_assets
            self.frame_assets = target / "frame"
        for name, source in folders.items():
            if not source.resolve().is_relative_to(self.config.root):
                raise ValueError(f"Invalid WebView asset directory: {source}")
            shutil.copytree(source, target / name, copy_function=render_file, ignore=check_tree)
        self.assets = target

    def __exit__(self, exc_type, *_):
        try:
            self._close(exc_type)
        finally:
            self._dpi_context.__exit__(None, None, None)

    def _close(self, exc_type):
        self.closing = True
        self.ui.close()
        errors = []
        try:
            for window in reversed(list(self.windows.values())):
                try:
                    window.close()
                except OSError as error:
                    errors.append(error)
        finally:
            for icon in self.window_icons:
                destroy_icon(icon)
            self.window_icons = ()
            self.retired_frames.clear()
            environment, self.environment = self.environment, None
            release(environment)
            co_uninitialize()
            self.callbacks.clear()
            try:
                if self.runtime is not None:
                    self.runtime.close()
            finally:
                if self._rendered_assets is not None:
                    self._rendered_assets.cleanup()
                    self._rendered_assets = None
        if errors and exc_type is None:
            raise ExceptionGroup("Failed to close WebView2 windows", errors)

    def environment_ready(self, status, environment):
        if self.closing:
            return
        check(status)
        add_ref(environment)
        self.environment = environment
        self.engine_version = string(environment, 5)  # get_BrowserVersionString

    @contextmanager
    def callback(self, iid, signature, handler):
        callback = Callback(iid, signature, handler, self.callback_error)
        self.callbacks.append(callback)
        try:
            yield callback.pointer
        finally:
            callback.references -= 1  # Release the registering caller's reference.

    def callback_error(self, error):
        if self.error is None:
            self.error = error

    def wait(self, condition, what, timeout=DEFAULT_STARTUP_TIMEOUT_MS / 1000):
        deadline = time.monotonic() + timeout if timeout is not None else None
        message = w.MSG()
        while True:
            for _ in range(self.config.runtime.ui_batch_size):
                if not peek_message(c.byref(message), None, 0, 0, 1):  # PM_REMOVE
                    break
                if message.message == WM_HOTKEY and not message.hWnd:
                    self.notify_plugins("on_hotkey", message.wParam, message.lParam & 0xffff,
                                        (message.lParam >> 16) & 0xffff)
                    continue
                if message.message in (0x100, 0x104) and any(
                        item.desktop.menus.accelerate(message) for item in tuple(self.windows.values())):
                    continue
                translate_message(c.byref(message))
                dispatch_message(c.byref(message))
            while self.retired_frames:
                window, frame = self.retired_frames.popleft()
                window.release_frame(frame)
            self.callbacks[:] = [callback for callback in self.callbacks if callback.references]
            for label, window in tuple(self.windows.items()):
                if not window.alive:
                    window.close()
                    del self.windows[label]
                elif window.controller_aborted:
                    raise OSError(f"WebView2 controller creation was aborted for {label}")
                else:
                    window.update_bounds()
                    window.desktop.tick()
            self.ui.drain()
            self.deliver_completions()
            if self.activation is not None:
                self.activation.pump(self)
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

    def notify_plugins(self, hook, *args):
        return self.plugins is None or self.plugins.notify(hook, *args)

    def deliver_completions(self):
        sessions = {window.session.id: window for window in self.windows.values() if window.session}
        for completion in self.runtime.drain():
            window = sessions.get(completion.key[0])
            if window is not None:
                response = window.session.complete(completion)
                if response is not None:
                    window.send(response)

    def emit(self, topic, payload):
        count = 0
        for window in self.windows.values():
            if window.ready:
                events = window.session.events(topic, payload)
                for event in events:
                    window.send(event)
                count += len(events)
        return count


class Window:
    def __init__(self, app, label):
        self.app = app
        self.origins = app.origins
        self.label = label
        self.identity = uuid.uuid4().hex
        self.controller = self.view = self.view4 = None
        self.controller_visible = None
        self.session = None
        self.frame = None
        self.frame_navigation = None
        self.frame_name = None
        self.bootstrap_token = secrets.token_hex(32)
        self.frames = set()
        self.navigation = None
        self.rejected_navigation_count = 0
        self.bound_frame_session = None
        self.events = []
        self.bounds = None
        self.position = None
        self.closed = False
        self.controller_aborted = False
        self.tray = None
        title = app.config.window_title(label)
        self.is_menu = label == app.config.tray.menu_window
        self.menu_focused = False
        width, height, decorations = app.config.window_geometry(label)
        self.hwnd = create_window(title, width, height)
        c.set_last_error(0)
        previous = set_window_data(self.hwnd, GWLP_USERDATA, id(self))
        if previous == 0 and c.get_last_error():
            error = c.WinError(c.get_last_error())
            destroy_window(self.hwnd)
            raise error
        if not decorations:
            try:
                win32.set_decorations(self.hwnd, False)
            except Exception:
                destroy_window(self.hwnd)
                raise
        set_window_icons(self.hwnd, app.window_icons)
        from .win32_desktop import Desktop
        self.desktop = Desktop(self)
        if self.is_menu:
            win32.configure_menu_window(self.hwnd)
        if app.visible and not self.is_menu:
            if app.config.minimize_to_tray and label == app.config.windows[0]:
                from .win32_tray import TrayWindow

                icon = app.window_icons[0] if app.window_icons else None
                self.tray = TrayWindow(self.hwnd, title, icon, tray_menu(self),
                                       lambda x, y: show_tray_window(app, x, y))
            show_window(self.hwnd, 5)  # SW_SHOW

    @property
    def alive(self):
        return is_window(self.hwnd) and get_window_data(self.hwnd, GWLP_USERDATA) == id(self)

    @property
    def ready(self):
        return self.session is not None and self.session.ready

    def start(self):
        self.desktop.menus.inherit()
        with self.app.callback(
            "6c4819f3-c9b7-4260-8127-c9f5bde7f68c", (HRESULT, P), self.controller_ready
        ) as completion:
            call(self.app.environment, 3, (w.HWND, P), self.hwnd, completion)

    def controller_ready(self, status, controller):
        if self.closed or self.app.closing or not self.alive:
            if status >= 0 and controller:
                call(controller, 24, ())  # Close a controller that completed after window teardown.
            return
        if status == -2147467260:  # E_ABORT can arrive inside DestroyWindow, before the HWND is invalid.
            self.controller_aborted = True
            return
        if status < 0:
            raise OSError(f"WebView2 controller for {self.label} returned HRESULT 0x{status & 0xffffffff:08X}")
        add_ref(controller)
        self.controller = controller
        self.view = output(controller, 25, P)  # get_CoreWebView2
        from .win32_drop import attach
        try:
            self.desktop.drop_target = attach(self)
        except OSError:
            import logging
            logging.getLogger(__name__).warning("Native file drops unavailable", exc_info=True)
        settings = output(self.view, 3, P)
        try:
            for slot in (8, 12, 14, 16):  # dialogs, devtools, menus, host objects
                call(settings, slot, (w.BOOL,), slot == 12 and getattr(self.app, "devtools", False))
        finally:
            release(settings)
        view3 = query(self.view, ICORE3)
        try:
            root = self.app.assets / self.app.mode
            self.map_folder(view3, self.origins.app, root)
            self.map_folder(view3, self.origins.sdk, self.app.assets / "sdk", 1)
            if self.app.mode == "isolation":
                # Allow the cross-origin frame navigation and keep CORS reads denied.
                self.map_folder(view3, self.origins.isolation, self.app.frame_assets, 2)
        finally:
            release(view3)
        self.listen(self.view, 7, "9adbe429-f36d-432b-9ddc-f8881fbd76e3", self.navigating)
        self.listen(self.view, 15, "d33a35bf-1c49-4f98-93ab-006e0533fe1c", self.navigated)
        self.listen(self.view, 25, "79e0aea4-990b-42d9-aa1d-0fcc2e5bc7f1", self.renderer_failed)
        self.listen(self.view, 34, "57213f19-00e6-49fa-8e07-898ea01ecbd2", self.receive)
        self.listen(self.view, 44, "d4c185fe-c81c-4989-97af-2d3fa7ab5651", self.block_new_window)
        self.listen(self.view, 23, "15e1c6a3-c72a-4df3-91d7-d097fbec6bfd", self.block_permission)
        self.view4 = query(self.view, ICORE4)
        self.listen(self.view4, 64, "4bac7e9c-199e-49ed-87ed-249303acf019", self.document_loaded)
        self.listen(self.view4, 73, "38059770-9baa-11eb-a8b3-0242ac130003", self.frame_created)
        self.update_bounds()
        if self.app.mode == "isolation":
            self.install_frame_bootstrap()
        else:
            self.navigate()

    def present_menu(self, x, y):
        from .win32_tray import set_foreground
        if not win32.position_menu(self.hwnd, x, y):
            return False
        show_window(self.hwnd, 5)
        set_foreground(self.hwnd)
        self.menu_focused = win32.foreground_window() == self.hwnd
        self.sync_visibility()
        return True

    def sync_visibility(self):
        # ShowWindow changes the HWND but leaves a controller created hidden
        # invisible. Embedded views must also follow the top-level minimize state.
        if not self.controller or not self.alive:
            return
        visible = bool(win32.is_visible(self.hwnd) and
                       not win32.is_minimized(win32.get_ancestor(self.hwnd, 2)))  # GA_ROOT
        if visible != self.controller_visible:
            call(self.controller, 4, (w.BOOL,), visible)  # put_IsVisible
            self.controller_visible = visible

    def update_bounds(self):
        if self.is_menu and win32.is_visible(self.hwnd):
            if win32.foreground_window() == self.hwnd:
                self.menu_focused = True
            elif self.menu_focused:
                self.menu_focused = False
                show_window(self.hwnd, 0)
        if self.controller is None:
            return
        self.sync_visibility()  # Includes native tray and window manager changes.
        rectangle = w.RECT()
        if client_rect(self.hwnd, c.byref(rectangle)):
            bounds = (rectangle.left, rectangle.top, rectangle.right, rectangle.bottom)
            if bounds != self.bounds:
                call(self.controller, 6, (w.RECT,), rectangle)
                self.bounds = bounds
        if window_rect(self.hwnd, c.byref(rectangle)):
            position = (rectangle.left, rectangle.top)
            if self.position is not None and position != self.position:
                call(self.controller, 23, ())  # NotifyParentWindowPositionChanged
            self.position = position

    def activate(self):
        if self.tray and self.tray.hidden:
            self.restore_from_tray()
        elif win32.is_minimized(self.hwnd):
            show_window(self.hwnd, 9)  # SW_RESTORE
        elif not win32.is_visible(self.hwnd):
            show_window(self.hwnd, 5)  # SW_SHOW
        self.control("set-focus", None)

    def restore_from_tray(self):
        if self.tray and self.tray.hidden:
            self.tray.restore()
            self.sync_visibility()

    def handle(self, session_id):
        return document_handle(self, session_id)

    def control(self, action, value):
        hwnd = self.hwnd
        if action == "tray":
            return run_tray_action(self, value)
        if action == "title":
            text = c.create_unicode_buffer(win32.text_length(hwnd) + 1)
            win32.get_window_text(hwnd, text, len(text))
            return text.value
        if action == "set-title":
            if not set_window_text(hwnd, value):
                raise c.WinError(c.get_last_error())
        elif action == "is-decorated":
            return bool(get_window_data(hwnd, win32.GWL_STYLE) & win32.WS_CAPTION)
        elif action == "set-decorations":
            win32.set_decorations(hwnd, value)
        elif action == "is-maximized":
            return bool(win32.is_maximized(hwnd))
        elif action == "is-visible":
            return bool(win32.is_visible(hwnd))
        elif action == "start-dragging":
            win32.start_dragging(hwnd)
        elif action == "minimize":
            from .win32_tray import WM_SYSCOMMAND, SC_MINIMIZE
            if self.tray or self.control("is-decorated", None):
                win32.send_message(hwnd, WM_SYSCOMMAND, SC_MINIMIZE, 0)
            else:
                show_window(hwnd, 6)  # SW_MINIMIZE
            self.sync_visibility()
        elif action == "close":
            from .win32_tray import post_message
            post_message(hwnd, 0x0010, 0, 0)  # WM_CLOSE
        elif action == "set-focus":
            from .win32_tray import set_foreground
            self.restore_from_tray()
            set_foreground(hwnd)
        else:
            if action == "toggle-maximize":
                action = "unmaximize" if win32.is_maximized(hwnd) else "maximize"
            if action == "unminimize" and self.tray and self.tray.hidden:
                return self.restore_from_tray()
            state = {"maximize": 3, "unmaximize": 9, "unminimize": 9, "show": 5, "hide": 0}[action]
            show_window(hwnd, state)
            self.sync_visibility()

    def navigate(self):
        call(self.view, 5, (W,), self.origins.app_url)

    def install_frame_bootstrap(self):
        # Capture DOM methods before application scripts execute. The later native call
        # can only create the pinned isolation document, once per top-level document.
        script = f"""(() => {{
            if (window !== window.top || location.href !== {json.dumps(self.origins.app_url)}) return;
            const expected = {json.dumps(self.bootstrap_token)};
            const create = document.createElement.bind(document);
            const append = Function.prototype.call.bind(Node.prototype.appendChild);
            const set = Function.prototype.call.bind(Element.prototype.setAttribute);
            const getBody = Object.getOwnPropertyDescriptor(Document.prototype, "body").get.bind(document);
            let used = false;
            Object.defineProperty(window, "__serpensCreateIsolation", {{
                value(token, name) {{
                    if (used || token !== expected) return false;
                    used = true;
                    const frame = create("iframe");
                    set(frame, "id", "serpens-isolation");
                    set(frame, "name", name);
                    set(frame, "sandbox", "allow-scripts allow-same-origin");
                    set(frame, "hidden", "");
                    set(frame, "src", {json.dumps(self.origins.frame_url)});
                    append(getBody(), frame);
                    return true;
                }},
            }});
        }})()"""

        def installed(status, _):
            if not self.closed and not self.app.closing and self.alive:
                check(status)
                self.navigate()

        with self.app.callback(
            "b99369f3-9b11-47b5-bc6f-8e7895fcea17", (HRESULT, W), installed
        ) as done:
            call(self.view, 27, (W, P), script, done)

    @staticmethod
    def map_folder(view3, origin, directory, access=0):
        call(view3, 71, (W, W, c.c_int), origin.removeprefix("https://"), str(directory), access)

    def listen(self, interface, slot, iid, handler):
        token = TOKEN()
        with self.app.callback(iid, (P, P), handler) as callback:
            call(interface, slot, (P, PTR(TOKEN)), callback, c.byref(token))
        self.events.append((interface, slot + 1, token))

    def navigating(self, _, args):
        if string(args, 3) != self.origins.app_url or not self.app.notify_plugins("on_navigation", self.label, self.origins.app_url):
            call(args, 8, (w.BOOL,), True)
            # Record the policy decision itself. A failed completion for a
            # superseded navigation is not evidence that this request was denied.
            self.rejected_navigation_count += 1
            return
        self.revoke_session()
        self.frame = self.frame_navigation = self.bound_frame_session = self.frame_name = None
        self.navigation = output(args, 9, c.c_uint64)

    def navigated(self, _, args):
        navigation = output(args, 5, c.c_uint64)
        if not output(args, 3, w.BOOL) and navigation == self.navigation:
            self.revoke_session()

    def document_loaded(self, _, args):
        # The document can run the bridge while subresources still hold the load event.
        if self.session is not None or output(args, 3, c.c_uint64) != self.navigation:
            return
        if string(self.view, 4) != self.origins.app_url:
            return
        self.session = Session(
            self.app.mode, self.identity, Peer(self.label, "windows", "app"),
            self.app.authority, self.app.trace, self.app.commands, self.app.topics, self.app.runtime,
            self.handle, self.app.handle, sender=self.send,
        )
        if self.session.channel:
            self.frame_name = f"serpens-{uuid.uuid4().hex}"
            arguments = json.dumps([self.bootstrap_token, self.frame_name])
            self.execute(
                f"window.__serpensCreateIsolation(...{arguments})",
                session_id=self.session.id,
            )
        else:
            self.send(self.session.message("bootstrap"))

    def frame_created(self, _, args):
        if self.session:
            self.session.record("native", "frame_created")
        frame = output(args, 3, P)
        try:
            frame2 = query(frame, IFRAME2)
        finally:
            release(frame)
        self.frames.add(frame2)
        try:
            # Hold the interface until its event tokens have been removed.
            self.listen(frame2, 11, "e79908bf-2d5d-4968-83db-263fea2c1da3",
                        lambda _, event: self.frame_navigating(frame2, event))
            self.listen(frame2, 17, "38d9520d-340f-4d1e-a775-43fce9753683",
                        lambda _, event: self.frame_loaded(frame2, event))
            self.listen(frame2, 8, "59dd7b4c-9baa-11eb-a8b3-0242ac130003",
                        lambda *_: self.frame_destroyed(frame2))
        except BaseException:
            self.release_frame(frame2)
            raise

    def frame_navigating(self, frame, args):
        exact_source = string(args, 3) == self.origins.frame_url
        if self.session:
            self.session.record("native", "isolation_navigation" if exact_source else "other_frame_navigation")
        if (
            self.session is None or self.session.channel is None
            or self.frame is not None or not exact_source or string(frame, 3) != self.frame_name
        ):
            call(args, 8, (w.BOOL,), True)
            return
        self.frame = frame
        self.bound_frame_session = self.session
        self.frame_navigation = output(args, 9, c.c_uint64)

    def frame_loaded(self, frame, args):
        if self.session:
            self.session.record("native", "frame_dom_loaded")
        if (self.frame != frame or self.session is None or self.session != self.bound_frame_session
                or output(args, 3, c.c_uint64) != self.frame_navigation):
            return
        channel = self.session.channel
        session_id = channel.session
        key = base64.b64encode(channel.key).decode("ascii")
        arguments = json.dumps([key, session_id, channel.window])
        self.execute(
            f"""(() => {{
                if (location.href !== {json.dumps(self.origins.frame_url)}) return "unexpected_document";
                if (typeof window.initializeIsolation !== "function") return "policy_unavailable";
                window.initializeIsolation(...{arguments});
                return "policy_started";
            }})()""",
            lambda result: self.record_frame_bootstrap(session_id, result),
            frame=frame,
            session_id=session_id,
        )

    def record_frame_bootstrap(self, session, result):
        if self.session and self.session.id == session:
            known = ("unexpected_document", "policy_unavailable", "policy_started")
            self.session.record("native", result if result in known else "frame_script_failed")

    def frame_destroyed(self, frame):
        if frame == self.frame:
            if self.session is self.bound_frame_session:
                self.revoke_session()
            self.frame = self.frame_navigation = self.bound_frame_session = None
        self.app.retired_frames.append((self, frame))

    def renderer_failed(self, *_):
        self.revoke_session()
        self.frame = self.frame_navigation = self.bound_frame_session = self.frame_name = None

    def revoke_session(self):
        if self.session is not None:
            if self.closed and self.ready:
                self.session.system_event("destroyed", {"label": self.label})
            self.desktop.reset_document()
            self.session.close()
            self.session = None

    @staticmethod
    def block_new_window(_, args):
        call(args, 6, (w.BOOL,), True)

    @staticmethod
    def block_permission(_, args):
        call(args, 7, (c.c_int,), 2)  # COREWEBVIEW2_PERMISSION_STATE_DENY

    def receive(self, _, args):
        if self.session is None or string(args, 3) != self.origins.app_url:
            return
        was_ready = self.session.ready
        response = self.session.receive(string(args, 4))
        if response is not None:
            self.send(response)
        if not was_ready and self.session.ready:
            self.app.notify_plugins("document_ready", self.label)
            self.session.system_event("window-created", {"label": self.label})
            self.session.system_event("webview-created", {"label": self.label})

    def reload(self):
        previous = self.session
        call(self.view, 31, ())  # Reload
        self.app.wait(lambda: self.ready and self.session is not previous, "reloaded document handshake")

    def send(self, message):
        call(self.view, 32, (W,), json.dumps(message, ensure_ascii=True))
        self.session.record("queued_for_page", message["type"], message.get("id"))

    def execute(self, script, done=None, frame=None, session_id=None):
        def completed(status, result):
            if (self.closed or self.app.closing
                    or (session_id and (self.session is None or self.session.id != session_id))):
                return
            check(status)
            if done:
                done(json.loads(result))

        with self.app.callback("49511172-cc67-4bca-9923-137112f4c4cc", (HRESULT, W), completed) as callback:
            call(frame or self.view, 19 if frame else 29, (W, P), script, callback)

    def run(self, expression):
        """Evaluate a test expression in the actual top-level renderer."""
        self.evaluate(f"""
            window.__e2e = null;
            (async () => {{ try {{
                window.__e2e = {{value: ({expression})}};
            }} catch (error) {{ window.__e2e = {{error: String(error)}}; }} }})();
            null;
        """)
        result = [None]

        def poll():
            result[0] = result[0] or self.evaluate("window.__e2e")
            return result[0] is not None

        self.app.wait(poll, "page test result")
        if "error" in result[0]:
            raise AssertionError(result[0]["error"])
        return result[0]["value"]

    def evaluate(self, expression):
        result = []
        self.execute(expression, result.append)
        self.app.wait(lambda: bool(result), "script completion")
        return result[0]

    def release_frame(self, frame):
        if frame not in self.frames:
            return
        self.frames.remove(frame)
        events = [(interface, slot, token) for interface, slot, token in self.events if interface == frame]
        self.events[:] = [event for event in self.events if event[0] != frame]
        self.remove_events(events)
        release(frame)

    @staticmethod
    def remove_events(events):
        for interface, remove_slot, token in reversed(events):
            try:
                call(interface, remove_slot, (TOKEN,), token)
            except OSError:
                # An engine-closed frame can already have dropped its handlers.
                pass

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.tray is not None:
            self.tray.close()
        self.revoke_session()
        self.desktop.close()
        self.bound_frame_session = None
        try:
            for frame in tuple(self.frames):
                self.release_frame(frame)
            self.remove_events(self.events)
            self.events.clear()
            if self.controller:
                call(self.controller, 24, ())  # Close
        finally:
            for interface in (self.view4, self.view, self.controller):
                release(interface)
            self.view4 = self.view = self.controller = None
            if self.alive:
                destroy_window(self.hwnd)
            self.app.notify_plugins("window_closed", self.label)
