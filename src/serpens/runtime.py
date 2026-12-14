"""Background command execution. The desktop host owns admission and delivery."""

import asyncio
from collections.abc import Callable, Iterator
from concurrent.futures import CancelledError, Future, ThreadPoolExecutor
from dataclasses import dataclass, field
import inspect
import logging
from queue import Empty, SimpleQueue
from threading import Event, Thread
from weakref import WeakValueDictionary
from typing import TYPE_CHECKING

from serpens.config import RuntimeSettings
from serpens.resources import Resources
from serpens.worker import WorkerEntry, WorkerExited, WorkerFailed, WorkerPool

if TYPE_CHECKING:
    from serpens.app import AppHandle, WindowHandle


_log = logging.getLogger(__name__)
RequestKey = tuple[str, str]


@dataclass
class CommandContext:
    resources: Resources | None = None
    window: "WindowHandle | None" = None
    app: "AppHandle | None" = None
    _session: object = field(default=None, repr=False)
    _cancelled: Event = field(default_factory=Event, init=False, repr=False)

    async def send(self, channel: str, payload) -> int:
        """Send one bounded, document-local channel event on the UI thread."""
        self.check_cancelled()
        if not self.window or not self._session:
            raise RuntimeError("No active document")
        def publish():
            self.check_cancelled()
            return self._session.publish_channel(channel, payload)
        return await asyncio.wrap_future(self.window.run_on_ui(publish))

    @property
    def cancelled(self) -> bool:
        return self._cancelled.is_set()

    def check_cancelled(self) -> None:
        if self.cancelled:
            raise CancelledError()


@dataclass(frozen=True)
class Completion:
    key: RequestKey
    value: object = None
    error: str | None = None


@dataclass
class _Job:
    context: CommandContext
    asynchronous: bool
    worker: bool = False
    task: asyncio.Task | None = None


class Runtime:
    """Runs async handlers on one loop and synchronous handlers on a bounded pool."""

    def __init__(self, *, workers: int | None = None, capacity: int | None = None,
                 settings: RuntimeSettings = RuntimeSettings()):
        self.settings = settings
        self.documents = WeakValueDictionary()
        workers = settings.workers if workers is None else workers
        capacity = settings.capacity if capacity is None else capacity
        if workers < 1 or capacity < 1:
            raise ValueError("Worker and capacity limits must be positive")
        self._capacity = capacity
        self._jobs: dict[RequestKey, _Job] = {}
        self._completed: SimpleQueue[Completion] = SimpleQueue()
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="serpens-command")
        self.workers = WorkerPool(settings)
        self._cleanup = ThreadPoolExecutor(max_workers=1, thread_name_prefix="serpens-cleanup")
        self._loop = asyncio.new_event_loop()
        self._thread = Thread(target=self._run_loop, name="serpens-async", daemon=True)
        self._closed = False
        self._thread.start()

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_forever()
            self._loop.run_until_complete(self._loop.shutdown_asyncgens())
        finally:
            self._loop.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def submit(
        self, key: RequestKey, handler: Callable | None, args: dict, context: CommandContext,
        *, on_start: Callable[[], None] = lambda: None,
        worker: WorkerEntry | None = None, scope: tuple[str, str] | None = None,
        on_worker: Callable = lambda *_: None,
    ) -> bool:
        if self._closed or key in self._jobs or len(self._jobs) >= self._capacity:
            return False
        asynchronous = worker is None and (inspect.iscoroutinefunction(handler) or inspect.iscoroutinefunction(
            getattr(handler, "__call__", None)
        ))
        if (worker is not None and scope is None) or (worker is None and handler is None):
            raise ValueError("A worker needs an authorized scope and an in-process command needs a handler")
        job = self._jobs[key] = _Job(context, asynchronous, worker is not None)

        def invoke():
            context.check_cancelled()
            on_start()
            if worker is not None:
                return self.workers.run(key, worker, args, scope, context, on_worker)
            return handler(**args)

        if asynchronous:
            self._loop.call_soon_threadsafe(self._start_async, key, job, invoke)
        else:
            future = self._pool.submit(invoke)
            future.add_done_callback(lambda completed: self._complete(key, completed))
        return True

    def _start_async(self, key: RequestKey, job: _Job, invoke: Callable) -> None:
        async def run():
            return await invoke()

        job.task = self._loop.create_task(run())
        job.task.add_done_callback(lambda completed: self._complete(key, completed))

    def _complete(self, key: RequestKey, future: Future | asyncio.Future) -> None:
        try:
            result = Completion(key, value=future.result())
        except (asyncio.CancelledError, CancelledError):
            result = Completion(key, error="CANCELLED")
        except WorkerExited:
            result = Completion(key, error="WORKER_EXITED")
        except WorkerFailed as error:
            result = Completion(key, error=error.code)
        except Exception:
            _log.exception("Command handler failed (request %s)", key[1])
            result = Completion(key, error="INTERNAL")
        self._completed.put(result)

    def drain(self) -> Iterator[Completion]:
        while True:
            try:
                result = self._completed.get_nowait()
            except Empty:
                return
            self._jobs.pop(result.key, None)
            yield result

    def cancel(self, key: RequestKey) -> None:
        job = self._jobs.get(key)
        if job is None or job.context.cancelled:
            return
        job.context._cancelled.set()
        if job.asynchronous:
            self._loop.call_soon_threadsafe(self._cancel_async, job)
        if job.worker:
            self.workers.cancel(key)

    def cleanup_resources(self, resources: Resources) -> None:
        callbacks = resources.retire()
        if callbacks:
            self._cleanup.submit(Resources.cleanup, callbacks)

    @staticmethod
    def _cancel_async(job: _Job) -> None:
        if job.task is not None:
            job.task.cancel()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        jobs = tuple(self._jobs.values())
        for key in self._jobs:
            self.cancel(key)
        self._pool.shutdown(wait=False, cancel_futures=True)
        self._cleanup.shutdown(wait=False)

        async def finish():
            pending = asyncio.all_tasks() - {asyncio.current_task()}
            tracked = {job.task for job in jobs if job.asynchronous}
            for task in pending - tracked:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            self._loop.stop()

        self._loop.call_soon_threadsafe(self._loop.create_task, finish())
        self._thread.join(timeout=self.settings.async_shutdown_timeout_ms / 1000)
        # A handler that delays cancellation can finish on the daemon loop.
        if self._thread.is_alive():
            _log.warning("Async command cleanup exceeded the shutdown wait")
        self.workers.close()
