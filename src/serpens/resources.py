"""Opaque, document-owned handles for paginated application data."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
import logging
import secrets
from threading import Lock

from serpens.config import RuntimeSettings


_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class _Resource:
    rows: tuple
    on_close: Callable[[], None] | None
    kind: str = "rows"


class Resources:
    def __init__(self, settings: RuntimeSettings = RuntimeSettings()):
        self.settings = settings
        self._entries: dict[str, _Resource] = {}
        self._lock = Lock()
        self._closed = False

    def add(self, rows: Iterable, *, on_close: Callable[[], None] | None = None) -> str:
        return self._add(_Resource(tuple(rows), on_close))

    def store(self, kind: str, value, *, on_close=None) -> str:
        if not kind or kind == "rows":
            raise ValueError("Expected an opaque resource type")
        return self._add(_Resource((value,), on_close, kind))

    def get(self, handle, kind):
        with self._lock:
            entry = self._entries[handle]
            if entry.kind != kind or kind == "rows":
                raise KeyError(handle)
            return entry.rows[0]

    def _add(self, resource):
        with self._lock:
            if self._closed:
                raise RuntimeError("Document resources are closed")
            if len(self._entries) >= self.settings.max_resources:
                raise RuntimeError("Document resource limit reached")
            handle = secrets.token_hex(24)
            self._entries[handle] = resource
            return handle

    def page(self, handle: str, offset: int, size: int) -> dict:
        if type(offset) is not int or offset < 0 or type(size) is not int or not 1 <= size <= self.settings.max_page_size:
            raise ValueError("Invalid resource page")
        with self._lock:
            if self._entries[handle].kind != "rows":
                raise KeyError(handle)
            rows = self._entries[handle].rows
            end = offset + size
            return {"items": list(rows[offset:end]), "next": end if end < len(rows) else None}

    def release(self, handle: str) -> None:
        with self._lock:
            resource = self._entries.pop(handle)
        if resource.on_close:
            resource.on_close()

    def close(self) -> None:
        self.cleanup(self.retire())

    def retire(self) -> tuple[Callable[[], None], ...]:
        """Invalidate handles immediately and return the caller-owned cleanup work."""
        with self._lock:
            self._closed = True
            entries, self._entries = self._entries, {}
        return tuple(resource.on_close for resource in entries.values() if resource.on_close is not None)

    @staticmethod
    def cleanup(callbacks: tuple[Callable[[], None], ...]) -> None:
        for callback in callbacks:
            try:
                callback()
            except Exception:
                _log.exception("Document resource cleanup failed")
