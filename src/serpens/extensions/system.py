"""Opt-in OS queries, foreground geolocation, rotating logs and fixed program invocations."""

import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import platform
import subprocess
import sys
import time
from weakref import WeakSet

from .base import Service, Refused


class OS(Service):
    def info(self, scope, ctx):
        queries = {"system": platform.system, "release": platform.release,
                   "version": platform.version, "arch": platform.machine}
        return {"data": queries[scope]()}


class Location(Service):
    def __init__(self, name, config):
        super().__init__(name, config)
        self.allowed = WeakSet()

    @staticmethod
    def _wait(operation, ctx):
        end = time.monotonic() + 30
        try:
            while int(operation.status) == 0:
                ctx.check_cancelled()
                if time.monotonic() >= end:
                    raise Refused("TIMEOUT")
                time.sleep(0.05)
            return operation.get_results()
        except BaseException:
            operation.cancel()
            raise

    def request(self, scope, ctx):
        if not ctx.window or scope != "current":
            raise Refused("NO_WINDOW")
        with self._mutex:
            self.allowed.discard(ctx.window)
        if sys.platform == "win32":
            from winrt.windows.devices.geolocation import Geolocator

            operation = ctx.window.run_on_ui(Geolocator.request_access_async).result(timeout=5)
            state = self._wait(operation, ctx).name.lower()
        else:
            from .geolocation import locate

            state = locate(self.config, ctx, authorize=True)
        ctx.check_cancelled()
        with self._mutex:
            if state == "allowed" and not self.closed:
                self.allowed.add(ctx.window)
        return {"state": state}

    def position(self, scope, ctx):
        with self._mutex:
            if scope != "current" or ctx.window not in self.allowed:
                raise Refused("APPROVAL_REQUIRED")
        if sys.platform != "win32":
            from .geolocation import locate

            try:
                return locate(self.config, ctx, authorize=False)
            except Refused:
                with self._mutex:
                    self.allowed.discard(ctx.window)
                raise
        from winrt.windows.devices.geolocation import Geolocator

        result = self._wait(Geolocator().get_geoposition_async(), ctx)
        coordinate = result.coordinate
        return {"latitude": coordinate.latitude, "longitude": coordinate.longitude,
                "accuracy": coordinate.accuracy}


class Log(Service):
    def write(self, scope, ctx, level, message):
        if not isinstance(message, str) or len(message) > 4096 or level not in ("INFO", "WARNING", "ERROR"):
            raise Refused("INVALID_ARGUMENT")
        with self._mutex:
            root = self.directory(scope)
            root.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(root / "app.log", maxBytes=256 * 1024, backupCount=3, encoding="utf-8")
            try:
                line = json.dumps({"time": time.time(), "level": level, "message": message}, ensure_ascii=False)
                record = logging.LogRecord(scope, getattr(logging, level), "", 0, line, (), None)
                if handler.shouldRollover(record):
                    handler.doRollover()
                handler.stream.write(line + "\n")
                handler.flush()
            finally:
                handler.close()
        return {}


class Shell(Service):
    """No shell parser or user arguments. Only named, fixed program specifications may run."""
    def __init__(self, name, config):
        super().__init__(name, config)
        self.children = set()

    def run(self, scope, ctx):
        spec = self.setting(scope)
        executable = Path(spec["program"])
        arguments = spec.get("args", [])
        if (not executable.is_absolute() or not executable.is_file()
                or executable.suffix.lower() in (".cmd", ".bat")
                or not isinstance(arguments, list) or not all(isinstance(x, str) for x in arguments)):
            raise Refused("INVALID_PROGRAM")
        with self._mutex:
            if self.closed or len(self.children) >= 4:
                raise Refused("BUSY")
            process = subprocess.Popen([executable, *arguments], stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, shell=False)
            self.children.add(process)
        try:
            until = time.monotonic() + 30
            while process.poll() is None:
                ctx.check_cancelled()
                if time.monotonic() >= until:
                    raise Refused("TIMEOUT")
                time.sleep(.05)
            return {"exitCode": process.returncode}
        finally:
            self._stop(process)

    def _stop(self, process):
        with self._mutex:
            self.children.discard(process)
            if process.poll() is None:
                process.kill()
                process.wait(timeout=3)

    def close(self):
        with self._mutex:
            super().close()
            for process in list(self.children):
                self._stop(process)
