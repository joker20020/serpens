"""Declared desktop entry points, strict external arguments and session-local delivery."""

from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
import hashlib
import json
import logging
import os
import re
import sqlite3
import time
from urllib.parse import unquote, urlsplit
from uuid import uuid4


_RESERVED = set("http https ftp ftps file data javascript blob about ws wss mailto tel sms news shell "
                "ms-settings ms-windows-store ms-appx ms-appdata ms-resource ms-search search-ms "
                "ms-windows-store-launch ms-windows-store-review windows defender outlook vbscript".split())
_EXECUTABLE = set("exe com bat cmd msi msp scr pif lnk url ps1 vbs vbe js jse wsf reg cpl dll sys hta".split())


@dataclass(frozen=True)
class ActivationOptions:
    single_instance: bool = False
    restore: bool = True
    window: str = "main"
    capacity: int = 32
    ttl_seconds: int = 60

    @classmethod
    def load(cls, values, windows):
        if not isinstance(values, dict) or values.keys() - cls.__annotations__.keys():
            raise ValueError("Invalid app.activation setting")
        result = cls(**{"window": windows[0], **values})
        if (result.window not in windows or type(result.single_instance) is not bool
                or type(result.restore) is not bool or type(result.capacity) is not int
                or not 1 <= result.capacity <= 1024 or type(result.ttl_seconds) is not int
                or not 1 <= result.ttl_seconds <= 3600):
            raise ValueError("Invalid app.activation settings")
        return result


@dataclass(frozen=True)
class FileType:
    id: str
    extensions: tuple[str, ...]
    name: str
    mime: str | None = None
    icon: str | None = None


@dataclass(frozen=True)
class Protocol:
    id: str
    schemes: tuple[str, ...]
    hosts: tuple[str, ...]
    paths: tuple[str, ...]


def _strings(values, pattern):
    if (not isinstance(values, list) or not values
            or any(not isinstance(v, str) or not re.fullmatch(pattern, v) for v in values)
            or len(set(values)) != len(values)):
        raise ValueError("Expected unique, valid activation selectors")
    return tuple(values)


def declarations(files, protocols, root):
    types, links = [], []
    ids, extensions, schemes = set(), set(), set()
    for entries, spec in ((files, FileType), (protocols, Protocol)):
        if not isinstance(entries, list):
            raise ValueError("Expected a list of activation declarations")
        for entry in entries:
            if not isinstance(entry, dict) or entry.keys() - spec.__annotations__.keys():
                raise ValueError("Invalid activation declaration")
            route, = _strings([entry.get("id")], r"[a-z][a-z0-9_-]{0,47}")
            if route in ids:
                raise ValueError("Duplicate activation route")
            ids.add(route)
            if spec is FileType:
                exts = _strings(entry.get("extensions"), r"[a-z0-9][a-z0-9_-]{0,30}")
                if extensions.intersection(exts) or _EXECUTABLE.intersection(exts):
                    raise ValueError("Duplicate or reserved file extension")
                extensions.update(exts)
                name = entry.get("name")
                if not isinstance(name, str) or not name.strip() or len(name) > 128 or _control(name):
                    raise ValueError("Invalid file type name")
                if "mime" in entry:
                    _strings([entry["mime"]], r"[a-z][a-z0-9.+-]*/[a-z0-9][a-z0-9.+_-]*")
                icon = entry.get("icon")
                if icon is not None:
                    if (not isinstance(icon, str) or PureWindowsPath(icon).anchor or _control(icon)
                            or PureWindowsPath(icon).suffix.lower() != ".ico" or ".." in PureWindowsPath(icon).parts):
                        raise ValueError("Expected a relative file type icon")
                    if root is not None:
                        path = (root / icon).resolve()
                        if not path.is_relative_to(root) or not path.is_file():
                            raise ValueError("Missing project file type icon")
                types.append(FileType(route, exts, name, entry.get("mime"), icon))
            else:
                names = _strings(entry.get("schemes"), r"[a-z][a-z0-9+.-]{1,62}")
                if schemes.intersection(names) or _RESERVED.intersection(names) or any(
                        name.startswith(("ms-", "windows.")) for name in names):
                    raise ValueError("Duplicate or reserved protocol")
                schemes.update(names)
                hosts = _strings(entry.get("hosts"), r"[a-z0-9][a-z0-9.-]{0,252}")
                if any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                       for host in hosts for label in host.split(".")):
                    raise ValueError("Invalid protocol host")
                paths = _strings(entry.get("paths", ["/"]), r"/(?:[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*)?")
                links.append(Protocol(route, names, hosts, paths))
    return tuple(types), tuple(links)


def _control(value):
    return any(ord(ch) < 32 or 127 <= ord(ch) <= 159 or 0xD800 <= ord(ch) <= 0xDFFF for ch in value)


def _match(config, kind, value):
    if not value or len(value) > 4096 or _control(value) or value.startswith("-") or '"' in value:
        raise ValueError("Invalid activation value")
    if kind == "file":
        path = Path(value)
        if not path.is_absolute() or value.startswith(("\\\\", "//")) or ":" in value[len(path.drive):]:
            raise ValueError("Expected an absolute local file")
        for item in config.build.file_associations:
            if path.suffix.lower()[1:] in item.extensions and path.is_file():
                return kind, item.id, value
    if kind == "url":
        if (any(ch.isspace() for ch in value) or "\\" in value or re.search(r"%(?![a-fA-F0-9]{2})", value)
                or _control(unquote(value, errors="strict"))):
            raise ValueError("Malformed activation URL")
        url = urlsplit(value)
        for item in config.build.protocols:
            if url.scheme in item.schemes and url.netloc.lower() in item.hosts and (url.path or "/") in item.paths:
                return kind, item.id, value
    raise ValueError("Undeclared or unavailable activation target")


def parse_open(config, args):
    if len(args) < 2 or len(args) > config.activation.capacity + 1 or (args[0] == "url" and len(args) != 2):
        raise ValueError("Invalid activation arguments")
    return [_match(config, args[0], value) for value in args[1:]]


def _lock(stream, acquire):
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK if acquire else msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB if acquire else fcntl.LOCK_UN)


def _session_id():
    if os.name != "nt":
        values = (os.getuid(), os.getenv("XDG_SESSION_ID"), os.getenv("WAYLAND_DISPLAY"), os.getenv("DISPLAY"))
        return hashlib.sha256(repr(values).encode()).hexdigest()[:24]
    import ctypes as c

    session = c.c_uint()
    if not c.windll.kernel32.ProcessIdToSessionId(os.getpid(), c.byref(session)):
        raise c.WinError()
    return session.value


class Inbox:
    """Serialize election and admission. A process lock is released even on abnormal exit."""

    def __init__(self, options, directory=None, identifier=None):
        self.options = options
        self.primary = True
        self.lock = None
        self.sent = {}
        self.restored = set()
        self.notifications = None
        self.last = 0
        self.next_prune = 0
        database = ":memory:"
        if directory is not None:
            directory.mkdir(parents=True, exist_ok=True)
            key = hashlib.sha256(identifier.encode()).hexdigest()[:32] + "-" + str(_session_id())
            database = directory / (key + ".sqlite")
        self.db = sqlite3.connect(database, timeout=3)
        try:
            self.db.execute("PRAGMA secure_delete=ON")
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                if directory is not None:
                    self.lock = (directory / (key + ".lock")).open("a+b")
                    self.lock.seek(0)
                    try:
                        _lock(self.lock, True)
                    except (PermissionError, BlockingIOError):
                        self.primary = False
                if self.primary:
                    self.db.execute("CREATE TABLE IF NOT EXISTS queue "
                                    "(id TEXT UNIQUE, expires REAL, kind TEXT, route TEXT, value TEXT)")
                    self.db.execute("DELETE FROM queue")
        except BaseException:
            self.db.close()
            if self.lock:
                self.lock.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        try:
            if self.primary:
                with self.db:
                    self.db.execute("DELETE FROM queue")
        finally:
            if self.lock:
                self.lock.close()
            self.db.close()

    def enqueue(self, events, *, ids=None, now=None):
        now = time.monotonic() if now is None else now
        ids = ids or [uuid4().hex for _ in events]
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if not self.primary:
                # Do not report success if the first process exited during the handoff.
                try:
                    _lock(self.lock, True)
                except (PermissionError, BlockingIOError):
                    pass
                else:
                    _lock(self.lock, False)
                    return False
            self.db.execute("DELETE FROM queue WHERE expires<=?", (now,))
            known = {key for key, in self.db.execute("SELECT id FROM queue")}
            new = set(ids) - known
            count, = self.db.execute("SELECT count(*) FROM queue WHERE value IS NOT NULL").fetchone()
            if count + len(new) > self.options.capacity:
                return False
            self.db.executemany("INSERT OR IGNORE INTO queue VALUES (?, ?, ?, ?, ?)",
                                [(key, now + self.options.ttl_seconds, *event)
                                 for key, event in zip(ids, events, strict=True)])
        return True

    def pending(self, now=None):
        now = time.monotonic() if now is None else now
        if now >= self.next_prune:
            with self.db:
                self.db.execute("DELETE FROM queue WHERE expires<=?", (now,))
            self.next_prune = now + 1
        rows = self.db.execute("SELECT id, kind, route, value FROM queue WHERE expires>? "
                               "AND value IS NOT NULL ORDER BY rowid", (now,))
        return [dict(requestId=key, kind=kind, route=route, value=value) for key, kind, route, value in rows]

    def ack(self, key):
        self.sent.pop(key, None)
        with self.db:
            self.db.execute("UPDATE queue SET value=NULL WHERE id=?", (key,))
            self.db.execute("DELETE FROM queue WHERE rowid IN (SELECT rowid FROM queue WHERE value IS NULL "
                            "ORDER BY rowid DESC LIMIT -1 OFFSET ?)", (self.options.capacity * 4,))

    def pump(self, host):
        now = time.monotonic()
        if now - self.last < 0.05:
            return
        self.last = now
        pending = self.pending(now)
        live = {e["requestId"] for e in pending}
        self.restored.intersection_update(live)
        for key, (session, ids) in tuple(self.sent.items()):
            if key not in live:
                for event in ids:
                    session.unacknowledged_events.pop(event, None)
                    session.event_receipts.pop(event, None)
                self.ack(key)
        for item in pending:
            key = item["requestId"]
            notification = item["kind"] == "notification"
            window = host.windows.get(self.options.window)
            if notification:
                if self.notifications is None:
                    self.ack(key)
                    continue
                if window is None:
                    window = host.windows.get(self.notifications.settings.fallback)
            if window is None or not window.ready:
                continue
            session = window.session
            sent_to, ids = self.sent.get(key, (None, ()))
            if sent_to is session and any(i in session.unacknowledged_events for i in ids):
                continue
            if notification:
                topic = "notifications.action"
                callback = self.notifications.action_handler(item["route"])
                if callback is None and not self._subscribed(session, topic, item["route"]):
                    continue
                try:
                    payload = self.notifications.resolve(item)
                except (sqlite3.Error, OSError):
                    logging.getLogger(__name__).warning("Notification storage unavailable")
                    self.ack(key)
                    continue
                if payload is None:
                    self.ack(key)
                    continue
            else:
                topic = "cli.arguments" if item["kind"] == "arguments" else "serpens.activation." + item["kind"]
                payload = item
            if notification and callback is not None:
                # The trusted application decides which window, if any, to restore.
                self._received(item)
                try:
                    callback(payload)
                except Exception:
                    logging.getLogger(__name__).exception("Notification action handler failed")
                continue
            if self.options.restore and key not in self.restored:
                window.activate()
                self.restored.add(key)
            if item["kind"] == "focus":
                topic = "singleinstance.activated"
                if not self._subscribed(session, topic, "launch"):
                    self.ack(key)
                    continue
                payload = {"kind": "focus", "route": "launch", "value": "", "requestId": key}
            elif not notification:
                if not self._subscribed(session, topic, item["route"]):
                    continue
                try:
                    if item["kind"] == "arguments":
                        from serpens.extensions.launch import parse_arguments
                        _, route, _ = parse_arguments(host.config, json.loads(item["value"]))
                    else:
                        _, route, _ = _match(host.config, item["kind"], item["value"])
                    if route != item["route"]:
                        raise ValueError("Unexpected route")
                except (ValueError, OSError):
                    self.ack(key)
                    continue
            messages = session.events(topic, payload)
            if messages:
                self.sent[key] = session, [m["event_id"] for m in messages]
                for message in messages:
                    session.event_receipts[message["event_id"]] = lambda event=item: self._received(event)
                    window.send(message)

    @staticmethod
    def _subscribed(session, topic, route):
        return (topic in session.topics and (topic, route) in session.subscriptions.values()
                and session.authority.allows(session.peer, session.topics[topic].permission, route))

    def _received(self, item):
        self.ack(item["requestId"])
        if item["kind"] == "notification":
            self.notifications.finish(item)
