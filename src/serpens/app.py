"""Application registration and the public window proxy."""

from collections.abc import Callable, Mapping
from concurrent.futures import Future
from dataclasses import dataclass
import json
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Lock

from serpens.config import RuntimeSettings
from serpens.ipc.protocol import Command, Topic
from serpens.paths import AppPaths
from serpens.worker import WorkerEntry


_PATH_COMMAND = "serpens.path.resolve"
_PATH_PERMISSION = "serpens:path-resolve"


def _check_registration_permission(permission: str) -> None:
    if permission == _PATH_PERMISSION:
        raise ValueError(f"{_PATH_PERMISSION} is reserved for Serpens directory queries")


class App:
    def __init__(self):
        self.commands: dict[str, Command] = {}
        self.topics: dict[str, Topic] = {}
        self.state: dict = {}
        self._paths: AppPaths | None = None

    @property
    def paths(self) -> AppPaths:
        if self._paths is None:
            raise RuntimeError("App.paths is available after project loading. Use AppPaths(app_id) during setup.")
        return self._paths

    def _bind_paths(self, app_id: str) -> None:
        if self._paths is not None:
            if self._paths.app_id != app_id:
                raise ValueError("The app already has paths for a different app.id")
            return

        if _PATH_COMMAND in self.commands:
            raise ValueError(f"Duplicate command {_PATH_COMMAND}")
        for item in (*self.commands.values(), *self.topics.values()):
            _check_registration_permission(item.permission)
        paths = AppPaths(app_id)

        def resolve_directory(*, directory: str) -> str | None:
            try:
                return str(paths.resolve(directory))
            except FileNotFoundError:
                return None

        self.commands[_PATH_COMMAND] = Command(
            _PATH_PERMISSION, "directory", {"directory": str}, resolve_directory, nullable=True,
        )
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


@dataclass(frozen=True)
class WindowHandle:
    label: str
    _title: Callable[[str], Future]

    def set_title(self, title: str) -> Future:
        if not isinstance(title, str):
            raise TypeError("Window title must be a string")
        return self._title(title)


@dataclass(frozen=True)
class AppHandle:
    _emit: Callable[[str, dict], Future]
    _quit: Callable[[], None] | None = None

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
