"""Application registration and the public window proxy."""

from collections.abc import Callable, Mapping
from concurrent.futures import Future
from dataclasses import dataclass
import json
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Lock

from serpens.ipc.protocol import Command, Topic
from serpens.worker import WorkerEntry


class App:
    def __init__(self):
        self.commands: dict[str, Command] = {}
        self.topics: dict[str, Topic] = {}
        self.state: dict = {}

    def command(self, name: str, *, permission: str, scope: str, params: Mapping[str, type],
                with_context: bool = False):
        def register(handler):
            if name in self.commands:
                raise ValueError(f"Duplicate command {name}")
            self.commands[name] = Command(permission, scope, dict(params), handler, with_context)
            return handler
        return register

    def event(self, name: str, *, permission: str, scope: str):
        if name in self.topics:
            raise ValueError(f"Duplicate event {name}")
        self.topics[name] = Topic(permission, scope)

    def process_command(self, name: str, *, permission: str, scope: str, params: Mapping[str, type],
                        entry: str, root: Path) -> None:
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

    def __init__(self):
        self._queue: Queue = Queue(maxsize=64)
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
        for _ in range(64):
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
