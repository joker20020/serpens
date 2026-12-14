"""Shared command adapter. Python callers may invoke services directly or use call()."""

from contextlib import contextmanager
import json
import os
from pathlib import Path, PureWindowsPath
import re
import sqlite3
import tempfile
from threading import RLock
from weakref import WeakKeyDictionary

from serpens.paths import AppPaths
from serpens.runtime import CommandContext
from .catalog import CATALOG


class Refused(Exception):
    """Stable, non-sensitive client error."""


def identifier(name):
    if not isinstance(name, str) or not re.fullmatch("[a-z][a-z0-9_-]{0,47}", name) or PureWindowsPath(name).is_reserved():
        raise Refused("INVALID_SCOPE")
    return name


def child(root, relative):
    if (not isinstance(relative, str) or not relative or ":" in relative or "\\" in relative
            or any(ord(c) < 32 for c in relative) or Path(relative).anchor):
        raise Refused("INVALID_PATH")
    parts = relative.split("/")
    if any(p in ("", ".", "..") or p.endswith((" ", ".")) or PureWindowsPath(p).is_reserved() for p in parts):
        raise Refused("INVALID_PATH")
    path = root
    for part in parts:
        path = path / part
        if path.is_symlink() or path.resolve() != path.absolute():
            raise Refused("INVALID_PATH")
    if path.is_file() and path.stat().st_nlink > 1:
        raise Refused("INVALID_PATH")
    return path


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".serpens-", delete=False) as out:
        tmp = Path(out.name)
        try:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        except BaseException:
            out.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


@contextmanager
def database(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=3)
    try:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
    finally:
        connection.close()


class Service:
    def __init__(self, name, config):
        self.name = name
        self.options = config.plugin_options.get(name, {})
        self.config = config
        self.data = AppPaths(config.package_id).app_data_dir().resolve() / "extensions"
        self._mutex = RLock()
        self._cleanups = WeakKeyDictionary()
        self.closed = False

    def on_document_close(self, window, cleanup):
        """Reserve one cleanup slot per document and service, even after reconnects."""
        with self._mutex:
            if window not in self._cleanups:
                self._cleanups[window] = window.on_close(lambda: cleanup(window))
            registration = self._cleanups[window]
        try:
            registration.result(timeout=5)
        except BaseException:
            with self._mutex:
                if registration.done() and self._cleanups.get(window) is registration:
                    del self._cleanups[window]
            raise

    def close(self):
        self.closed = True

    def setting(self, scope):
        try:
            return self.options["resources"][identifier(scope)]
        except KeyError:
            raise Refused("UNDECLARED_RESOURCE") from None

    def directory(self, scope):
        return child(self.data, self.name + "/" + identifier(scope))

    def call(self, operation, scope, *, context=None, **args):
        if operation not in CATALOG[self.name].commands.split():
            raise ValueError("Unknown desktop operation")
        context = context or CommandContext()
        context.check_cancelled()
        try:
            if self.closed:
                raise Refused("CLOSED")
            result = getattr(self, operation)(identifier(scope), context, **args)
            if len(json.dumps(result, allow_nan=False)) > 56 * 1024:
                raise Refused("RESPONSE_TOO_LARGE")
            return {"ok": True, "code": "", "value": result}
        except Refused as error:
            code = str(error)
        except (TypeError, ValueError, IndexError, KeyError, OverflowError):
            code = "INVALID_ARGUMENT"
        except (OSError, sqlite3.Error):
            code = "IO_ERROR"
        except ImportError:
            code = "UNAVAILABLE"
        return {"ok": False, "code": code, "value": {}}


class Plugin:
    def __init__(self, name):
        self.name = name

    def setup(self, ctx):
        spec = CATALOG[self.name]
        service = spec.load()(self.name, ctx.config)
        ctx.on_close(service.close)
        ctx.provide(service)

        def bind(operation):
            def handle(*, scope, params, context):
                if set(params) & {"self", "scope", "context", "ctx", "operation"}:
                    raise ValueError("Reserved argument")
                return service.call(operation, scope, context=context, **params)
            ctx.bind(f"{self.name}.{operation}", handle, with_context=True)

        for operation in spec.commands.split():
            bind(operation)
