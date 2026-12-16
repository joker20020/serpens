"""One isolated CPython process per opted-in task, with framed private pipes."""

import asyncio
from concurrent.futures import CancelledError
from dataclasses import dataclass
import importlib
from importlib.machinery import EXTENSION_SUFFIXES
import inspect
import json
import logging
import os
from pathlib import Path
import struct
import subprocess
import sys
from threading import Condition
import traceback
import uuid

from serpens.config import RuntimeSettings


_version = 1
_max_frame = 256 * 1024
_log = logging.getLogger(__name__)


class WorkerExited(RuntimeError):
    """The child exited without committing a valid response."""


class WorkerFailed(RuntimeError):
    """The child reported a handled Python exception."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


class FrameTooLarge(ValueError):
    """The encoded message exceeds the pipe frame limit."""


@dataclass(frozen=True)
class WorkerEntry:
    module: str
    function: str
    python_path: Path
    source: Path

    @classmethod
    def from_project(cls, target: str, root: Path):
        module, separator, function = target.partition(":")
        if not separator or not function.isidentifier() or not all(part.isidentifier() for part in module.split(".")):
            raise ValueError("Worker entry must be module:function")
        root = root.resolve(strict=True)
        base = root.joinpath(*module.split("."))
        matches = [path.resolve() for stem in (base, base / "__init__")
                   for suffix in (".py", *EXTENSION_SUFFIXES)
                   if (path := stem.with_suffix(suffix)).is_file()]
        if len(matches) != 1 or not matches[0].is_relative_to(root):
            raise ValueError(f"Worker module {module} must resolve to one source file inside {root}")
        return cls(module, function, root, matches[0])


def _read_exact(stream, size):
    content = bytearray()
    while len(content) < size:
        part = stream.read(size - len(content))
        if not part:
            raise EOFError("Worker pipe closed mid-frame")
        content.extend(part)
    return content


def read_frame(stream):
    size, = struct.unpack("!I", _read_exact(stream, 4))
    if not 0 < size <= _max_frame:
        raise ValueError("Invalid worker frame size")
    message = json.loads(_read_exact(stream, size).decode("utf-8"))
    if not isinstance(message, dict):
        raise ValueError("Expected an object in worker pipe")
    return message


def write_frame(stream, message):
    encoded = json.dumps(message, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode("utf-8")
    if not 0 < len(encoded) <= _max_frame:
        raise FrameTooLarge("Worker frame exceeds its size limit")
    remaining = memoryview(struct.pack("!I", len(encoded)) + encoded)
    while remaining:
        written = stream.write(remaining)
        if not written:
            raise BrokenPipeError("Worker pipe did not accept the frame")
        remaining = remaining[written:]
    stream.flush()


def _terminate(process):
    if process.poll() is None:
        try:
            process.kill()
        except ProcessLookupError:
            pass
        except OSError:
            if process.poll() is None:
                raise


def _reap(process, timeout_ms):
    _terminate(process)
    process.wait(timeout=timeout_ms / 1000)
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        wait = ctypes.WinDLL("kernel32", use_last_error=True).WaitForSingleObject
        wait.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        wait.restype = wintypes.DWORD
        # A cached exit code can precede the process handle becoming signaled.
        if wait(int(process._handle), timeout_ms) != 0:
            raise OSError("The worker process handle did not signal exit")


def _launch_worker():
    executable = Path(sys.executable)
    environment = os.environ.copy()
    if os.name == "nt":
        environment.pop("__PYVENV_LAUNCHER__", None)
        if sys.prefix != sys.base_prefix:
            # Mirror CPython's Windows venv redirector while keeping the direct
            # child handle attached to the interpreter that will execute the task.
            executable = Path(sys._base_executable)
            environment["__PYVENV_LAUNCHER__"] = sys.executable
        if executable.name.lower() == "pythonw.exe":
            executable = executable.with_name("python.exe")
    site_path = str(Path(__file__).resolve().parents[1])
    bootstrap = (
        "import site,sys; site.addsitedir(sys.argv[1]); "
        "from serpens.worker import _main; _main()"
    )
    return subprocess.Popen(
        [str(executable), "-I", "-B", "-c", bootstrap, site_path],
        env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL if sys.stderr is None else None, close_fds=True, bufsize=0,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )


class WorkerPool:
    """Tracks processes during launch, execution and reap. Runtime bounds admission."""

    def __init__(self, settings: RuntimeSettings = RuntimeSettings()):
        self.settings = settings
        self._condition = Condition()
        self._active = {}
        self._starting = set()
        self._closed = False

    def active_pids(self):
        with self._condition:
            return tuple(process.pid for process in self._active.values())

    def run(self, key, entry, args, scope, context, audit=lambda *_: None):
        context.check_cancelled()
        with self._condition:
            if self._closed:
                raise WorkerExited("Worker pool is closed")
            if key in self._active or key in self._starting:
                raise ValueError("Duplicate worker request")
            self._starting.add(key)
        try:
            process = _launch_worker()
        except BaseException as error:
            with self._condition:
                self._starting.remove(key)
                self._condition.notify_all()
            if isinstance(error, OSError):
                raise WorkerExited("Could not start the worker") from error
            raise
        with self._condition:
            self._starting.remove(key)
            self._active[key] = process
            stop = self._closed or context.cancelled
            self._condition.notify_all()
        task = uuid.uuid4().hex
        try:
            audit("worker_spawn", task, process.pid)
            if stop:
                _terminate(process)
                context.check_cancelled()
                raise WorkerExited("Closed during worker launch")
            ready = read_frame(process.stdout)
            if (
                ready.get("type") != "ready" or ready.get("v") != _version
                or ready.get("pid") != process.pid or not isinstance(ready.get("prefix"), str)
                or Path(ready["prefix"]).resolve() != Path(sys.prefix).resolve()
            ):
                raise WorkerExited("Worker did not establish the expected protocol")
            write_frame(process.stdin, {
                "v": _version, "task": task, "module": entry.module,
                "function": entry.function, "python_path": str(entry.python_path),
                "source": str(entry.source), "args": args, "scope": list(scope),
            })
            process.stdin.close()
            result = read_frame(process.stdout)
            if (process.wait(timeout=self.settings.worker_exit_timeout_ms / 1000) != 0
                    or result.get("v") != _version or result.get("task") != task):
                raise WorkerExited("Worker exited without a valid task result")
            if result.get("type") == "result" and "value" in result:
                return result["value"]
            if result.get("type") == "error" and result.get("code") in ("INTERNAL", "RESPONSE_TOO_LARGE"):
                raise WorkerFailed(result["code"])
            raise WorkerExited("Invalid worker response")
        except (EOFError, OSError, ValueError, RecursionError, subprocess.TimeoutExpired) as error:
            context.check_cancelled()
            raise WorkerExited("Worker disconnected") from error
        finally:
            try:
                _reap(process, self.settings.worker_shutdown_timeout_ms)
            finally:
                try:
                    for stream in (process.stdin, process.stdout):
                        try:
                            stream.close()
                        except OSError:
                            _log.debug("Could not close a disconnected worker pipe", exc_info=True)
                finally:
                    try:
                        audit("worker_exit", task, process.pid)
                    finally:
                        with self._condition:
                            del self._active[key]
                            self._condition.notify_all()

    def cancel(self, key):
        with self._condition:
            process = self._active.get(key)
        if process is not None:
            _terminate(process)

    def close(self):
        with self._condition:
            self._closed = True
            active = tuple(self._active.values())
        for process in active:
            _terminate(process)
        with self._condition:
            if not self._condition.wait_for(
                lambda: not self._starting and not self._active,
                timeout=self.settings.worker_shutdown_timeout_ms / 1000,
            ):
                raise TimeoutError("Python workers did not shut down")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def _execute(message):
    if message.get("v") != _version:
        raise ValueError("Unknown worker protocol")
    args = message["args"]
    field, expected = message["scope"]
    if not isinstance(expected, str) or args.get(field) != expected:
        raise ValueError("Arguments disagree with the authorized scope")
    sys.path.insert(0, message["python_path"])
    module = importlib.import_module(message["module"])
    if Path(module.__file__).resolve() != Path(message["source"]).resolve():
        raise ValueError("Worker module is outside its registered distribution")
    handler = getattr(module, message["function"])
    result = handler(**args)
    if inspect.isawaitable(result):
        async def wait():
            return await result

        return asyncio.run(wait())
    return result


def _main():
    # The inherited stdio pipes carry only protocol frames. Plugin reads and
    # writes through standard streams are redirected before loading its module.
    with os.fdopen(os.dup(0), "rb") as source, os.fdopen(os.dup(1), "wb") as sink:
        os.set_inheritable(source.fileno(), False)
        os.set_inheritable(sink.fileno(), False)
        with open(os.devnull, "rb") as empty:
            os.dup2(empty.fileno(), 0, inheritable=False)
        os.dup2(2, 1, inheritable=False)
        sys.stdout = sys.stderr
        write_frame(sink, {"type": "ready", "v": _version, "pid": os.getpid(), "prefix": sys.prefix})
        message = read_frame(source)
        task = message["task"]
        try:
            value = _execute(message)
            write_frame(sink, {"type": "result", "v": _version, "task": task, "value": value})
        except FrameTooLarge:
            write_frame(sink, {"type": "error", "v": _version, "task": task, "code": "RESPONSE_TOO_LARGE"})
        except Exception:
            traceback.print_exc()
            write_frame(sink, {"type": "error", "v": _version, "task": task, "code": "INTERNAL"})


if __name__ == "__main__":
    _main()
