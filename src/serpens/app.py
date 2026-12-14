"""Application registration and the public window proxy."""

from collections.abc import Callable, Mapping
from concurrent.futures import Future
from dataclasses import dataclass
import asyncio
import json
import logging
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Lock

from serpens.config import RuntimeSettings
from serpens.ipc.protocol import Command, Topic
from serpens.paths import AppPaths
from serpens import desktop
from serpens.worker import WorkerEntry


_PATH_COMMAND = "serpens.path.resolve"
_PATH_PERMISSION = "serpens:path-resolve"
_WINDOW_PERMISSION = "serpens:window-control"
_APP_PERMISSION = "serpens:app-info"
_TRAY_PERMISSION = "serpens:tray-action"
_WINDOW_ACTIONS = frozenset({
    "is-decorated", "set-decorations", "is-maximized", "maximize", "unmaximize", "toggle-maximize",
    "minimize", "unminimize", "show", "hide", "is-visible", "set-focus", "start-dragging", "close",
    "set-title", "title", "label",
})


def _check_registration_permission(permission: str) -> None:
    if permission in desktop.PERMISSIONS or permission in {
        "serpens:event-send", "serpens:event-listen", "serpens:system-listen", "serpens:channel",
        "serpens:resource", "serpens:asset", "serpens:permission-query", "serpens:path-operation",
    }:
        raise ValueError(f"{permission} is reserved for Serpens")
    if permission in ("serpens:open-file", "serpens:open-url"):
        raise ValueError("Reserved Serpens activation permission")
    if permission in (_WINDOW_PERMISSION, _APP_PERMISSION, _TRAY_PERMISSION):
        raise ValueError(f"{permission} is reserved for Serpens")
    if permission == _PATH_PERMISSION:
        raise ValueError(f"{_PATH_PERMISSION} is reserved for Serpens directory queries")


class App:
    def __init__(self):
        self.commands: dict[str, Command] = {}
        self.topics: dict[str, Topic] = {}
        self.state: dict = {}
        self._services: dict[str, object] = {}
        self._paths: AppPaths | None = None
        self.tray_items: dict[str, tuple[str, Callable]] = {}

    def plugin(self, plugin_id: str):
        """Look up a Python service published by an active plugin."""
        return self._services[plugin_id]

    @property
    def paths(self) -> AppPaths:
        if self._paths is None:
            raise RuntimeError("App.paths is available after project loading. Use AppPaths(app_id) during setup.")
        return self._paths

    def tray_item(self, item_id: str, label: str):
        """Register a synchronous UI callback receiving the current window and app handles."""
        if not isinstance(item_id, str) or not item_id or item_id in {"open", "exit"}:
            raise ValueError("A tray item requires a unique non-reserved ID")
        if not isinstance(label, str) or not label.strip() or any(ord(c) < 32 for c in label):
            raise ValueError("Invalid tray item label")

        def register(handler):
            if item_id in self.tray_items or not callable(handler) or asyncio.iscoroutinefunction(handler):
                raise ValueError("A tray item requires a unique ID and synchronous callback")
            self.tray_items[item_id] = label, handler
            return handler
        return register

    def _bind_desktop(self, config) -> None:
        app_id = config.package_id
        if self._paths is not None:
            if self._paths.app_id != app_id:
                raise ValueError("The app already has paths for a different app.id")
            return

        for name in (_PATH_COMMAND, "serpens.window.control", "serpens.app.info", "serpens.tray.action"):
            if name in self.commands:
                raise ValueError(f"Duplicate command {name}")
        for item in (*self.commands.values(), *self.topics.values()):
            _check_registration_permission(item.permission)
        for kind, routes in (("file", config.build.file_associations), ("url", config.build.protocols)):
            if routes:
                topic = f"serpens.activation.{kind}"
                if topic in self.topics:
                    raise ValueError(f"Duplicate activation topic {topic}")
                self.topics[topic] = Topic(f"serpens:open-{kind}", "route",
                                           {"requestId": str, "route": str, "kind": str, "value": str})
        paths = AppPaths(app_id, config.root)

        def resolve_directory(*, directory: str) -> str | None:
            try:
                return str(paths.resolve(directory))
            except FileNotFoundError:
                return None

        self.commands[_PATH_COMMAND] = Command(
            _PATH_PERMISSION, "directory", {"directory": str}, resolve_directory, nullable=True,
        )
        def app_info(*, field):
            if field in desktop.APP_FIELDS:
                return desktop.info(config, field)
            return {"identifier": config.identifier, "name": config.title or app_id, "version": config.version}.get(field)

        self.commands["serpens.app.info"] = Command(_APP_PERMISSION, "field", {"field": str}, app_info)
        self.commands["serpens.window.control"] = Command(
            _WINDOW_PERMISSION, "action", {"action": str, "value": str}, _control_window, with_context=True,
        )
        async def tray_action(*, action, context):
            context.check_cancelled()
            window = context.window
            if (not window or window.label != config.tray.menu_window
                    or action not in {"open", "exit", "dismiss"}):
                return None
            await asyncio.wrap_future(window._dispatch("tray", action))
            return True

        self.commands["serpens.tray.action"] = Command(
            _TRAY_PERMISSION, "action", {"action": str}, tray_action, with_context=True,
        )
        desktop.bind(self, config)
        from serpens.ipc.desktop import bind
        bind(self, config)
        self._paths = paths

    def command(self, name: str, *, permission: str, scope: str, params: Mapping[str, type],
                with_context: bool = False):
        _check_registration_permission(permission)

        def register(handler):
            if name in self.commands:
                raise ValueError(f"Duplicate command {name}")
            self.commands[name] = Command(permission, scope, dict(params), handler, with_context)
            return handler
        return register

    def event(self, name: str, *, permission: str, scope: str):
        _check_registration_permission(permission)
        if name in self.topics:
            raise ValueError(f"Duplicate event {name}")
        self.topics[name] = Topic(permission, scope)

    def process_command(self, name: str, *, permission: str, scope: str, params: Mapping[str, type],
                        entry: str, root: Path) -> None:
        _check_registration_permission(permission)
        if name in self.commands:
            raise ValueError(f"Duplicate command {name}")
        worker = WorkerEntry.from_project(entry, root)
        self.commands[name] = Command(permission, scope, dict(params), None, worker=worker)


async def _control_window(*, context, action, value):
    context.check_cancelled()
    if action not in _WINDOW_ACTIONS or context.window is None:
        return None
    if action == "set-decorations":
        if value not in ("true", "false"):
            return None
        value = value == "true"
    elif action == "set-title":
        if "\0" in value:
            return None
    elif value:
        return None
    if action == "label":
        return context.window.label
    result = await asyncio.wrap_future(context.window._dispatch(action, value))
    return True if result is None else result


def show_tray_window(app, x=None, y=None):
    popup = app.windows.get(app.config.tray.menu_window)
    if popup is None or popup.closed or not popup.ready:
        return False
    return popup.present_menu(x, y)


def run_tray_action(popup, action):
    app = popup.app
    if popup.label != app.config.tray.menu_window:
        raise ValueError("Only the designated tray window can send menu actions")
    popup.control("hide", None)
    if action == "open":
        main = app.windows.get(app.config.windows[0])
        if main:
            main.restore_from_tray()
    elif action == "exit":
        app.handle.quit()


def tray_menu(window):
    settings = window.app.config.tray
    entries = [(settings.open_label, window.restore_from_tray)]

    def callback(handler):
        def activate():
            if window.session is not None and window.ready:
                try:
                    handler(window.handle(window.session.id), window.app.handle)
                except Exception:
                    logging.getLogger(__name__).exception("Tray item callback failed")
        return activate

    if settings.menu_window:
        entries.append((settings.menu_label, lambda: show_tray_window(window.app)))
    for label, handler in window.app.tray_items.values():
        entries.append((label, callback(handler)))
    entries.append((settings.exit_label, window.app.handle.quit))
    return entries


@dataclass(frozen=True)
class WindowHandle:
    label: str
    _dispatch: Callable[[str, object], Future]

    def run_on_ui(self, callback: Callable) -> Future:
        """Schedule a brief synchronous operation only while this document is alive."""
        return self._dispatch("run-on-ui", callback)

    def on_close(self, callback: Callable[[], None]) -> Future:
        """Register a UI-thread cleanup for this document, including navigation."""
        return self._dispatch("on-close", callback)

    def emit(self, topic: str, payload: dict) -> Future:
        """Send only to authorized subscriptions of this exact document."""
        return self._dispatch("emit", (topic, json.loads(json.dumps(payload, allow_nan=False))))

    def inner_size(self) -> Future:
        return self._dispatch("inner-size", None)

    def outer_size(self) -> Future:
        return self._dispatch("outer-size", None)

    def outer_position(self) -> Future:
        return self._dispatch("outer-position", None)

    def set_position(self, x: int, y: int) -> Future:
        return self._dispatch("set-position", {"x": x, "y": y})

    def set_size(self, width: int, height: int) -> Future:
        return self._dispatch("set-size", {"width": width, "height": height})

    def set_outer_size(self, width: int, height: int) -> Future:
        return self._dispatch("set-outer-size", {"width": width, "height": height})

    def current_monitor(self) -> Future:
        return self._dispatch("current-monitor", None)

    def available_monitors(self) -> Future:
        return self._dispatch("available-monitors", None)

    def scale_factor(self) -> Future:
        return self._dispatch("scale-factor", None)

    def center(self) -> Future:
        return self._dispatch("center", None)

    def set_fullscreen(self, enabled: bool) -> Future:
        return self._dispatch("set-fullscreen", enabled)

    def set_always_on_top(self, enabled: bool) -> Future:
        return self._dispatch("set-always-on-top", enabled)

    def set_title(self, title: str) -> Future:
        if not isinstance(title, str):
            raise TypeError("Window title must be a string")
        return self._dispatch("set-title", title)

    def set_decorations(self, enabled: bool) -> Future:
        if type(enabled) is not bool:
            raise TypeError("Expected a boolean")
        return self._dispatch("set-decorations", enabled)

    def is_decorated(self) -> Future:
        return self._dispatch("is-decorated", None)

    def minimize(self) -> Future:
        return self._dispatch("minimize", None)

    def unminimize(self) -> Future:
        return self._dispatch("unminimize", None)

    def maximize(self) -> Future:
        return self._dispatch("maximize", None)

    def unmaximize(self) -> Future:
        return self._dispatch("unmaximize", None)

    def is_maximized(self) -> Future:
        return self._dispatch("is-maximized", None)

    def toggle_maximize(self) -> Future:
        return self._dispatch("toggle-maximize", None)

    def show(self) -> Future:
        return self._dispatch("show", None)

    def hide(self) -> Future:
        return self._dispatch("hide", None)

    def is_visible(self) -> Future:
        return self._dispatch("is-visible", None)

    def set_focus(self) -> Future:
        return self._dispatch("set-focus", None)

    def start_dragging(self) -> Future:
        return self._dispatch("start-dragging", None)

    def close(self) -> Future:
        return self._dispatch("close", None)


def document_handle(window, session_id: str) -> WindowHandle:
    """Shared by all native hosts. Resolve identity on the UI thread, not at enqueue time."""
    def dispatch(action, value):
        def update():
            session = window.session
            if (session is None or session.closed or session.id != session_id
                    or getattr(window, "closed", False) or not getattr(window, "alive", True)):
                raise RuntimeError("Window document is closed")
            if action == "run-on-ui":
                return value()
            if action == "on-close":
                return session.on_close(value)
            if action == "emit":
                count = 0
                for event in session.events(*value):
                    if window.send(event) is False:
                        break
                    count += 1
                return count
            return desktop.dispatch(window, action, value)
        return window.app.ui.submit(update)

    return WindowHandle(window.label, dispatch)


@dataclass(frozen=True)
class AppHandle:
    _emit: Callable[[str, dict], Future]
    _quit: Callable[[], None] | None = None
    _submit: Callable[[Callable], Future] | None = None

    def run_on_ui(self, callback: Callable) -> Future:
        if self._submit is None:
            raise RuntimeError("This application handle has no UI queue")
        return self._submit(callback)

    def emit(self, topic: str, payload: dict) -> Future:
        snapshot = json.loads(json.dumps(payload, allow_nan=False))
        return self._emit(topic, snapshot)

    def quit(self) -> None:
        if self._quit is None:
            raise RuntimeError("This application handle cannot request exit")
        self._quit()


class UiQueue:
    """Multithreaded callers enqueue brief operations for the owning GUI thread."""

    def __init__(self, capacity=RuntimeSettings.ui_queue_capacity):
        self._queue: Queue = Queue(maxsize=capacity)
        self._lock = Lock()
        self._closed = False

    def submit(self, callback: Callable) -> Future:
        future = Future()
        with self._lock:
            if self._closed:
                future.set_exception(RuntimeError("Application is closed"))
            else:
                try:
                    self._queue.put_nowait((future, callback))
                except Full:
                    future.set_exception(RuntimeError("UI queue is busy"))
        return future

    def drain(self) -> None:
        for _ in range(self._queue.maxsize):
            try:
                future, callback = self._queue.get_nowait()
            except Empty:
                break
            if future.set_running_or_notify_cancel():
                try:
                    result = callback()
                except Exception as error:
                    future.set_exception(error)
                else:
                    future.set_result(result)

    def close(self) -> None:
        with self._lock:
            self._closed = True
        while True:
            try:
                future, _ = self._queue.get_nowait()
            except Empty:
                return
            if future.set_running_or_notify_cancel():
                future.set_exception(RuntimeError("Application is closed"))
