"""Scoped desktop notifications for installed Serpens applications."""

from contextlib import contextmanager
from pathlib import Path
import inspect
import json
import logging
import os
import re
import secrets
import sqlite3
import sys
import time
from threading import Lock
from weakref import WeakKeyDictionary

from serpens.notification_identity import scheme
from .windows import Windows, tag, xml_for


def _id(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", value)


def _image(root, value):
    if isinstance(value, str) and not Path(value).anchor and '..' not in Path(value).parts:
        path = (root / value).resolve()
        if path.is_relative_to(root) and path.suffix.lower() == ".png" and path.is_file():
            return path
    raise ValueError("Notification icons must be project-local PNG files")


def _limit(options, key, default, maximum):
    value = options.get(key, default)
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(f"Invalid notifications.{key}")
    return value


class Settings:
    def __init__(self, config):
        options = config.plugin_options["notifications"]
        if options.keys() - {"categories", "icons", "capacity", "per_minute", "ttl_seconds",
                             "app_icon", "quiet", "fallback_window"}:
            raise ValueError("Unknown notification option")
        self.identifier = config.identifier
        if not re.fullmatch(r"[A-Za-z][\w.-]{0,127}", self.identifier, re.ASCII):
            raise ValueError("Invalid desktop notification identity")
        self.scheme = scheme(config.identifier)
        if any(self.scheme in route.schemes for route in config.build.protocols):
            raise ValueError("Reserved notification scheme")
        self.capacity = _limit(options, "capacity", 32, 256)
        self.per_minute = _limit(options, "per_minute", 12, 120)
        self.ttl = _limit(options, "ttl_seconds", 3600, 604800)
        self.quiet = options.get("quiet", False)
        self.fallback = options.get("fallback_window")
        if type(self.quiet) is not bool or self.fallback is not None and self.fallback not in config.windows:
            raise ValueError("Invalid notification quiet mode or fallback window")
        _image(config.root, options.get("app_icon", "sdk/serpens.png"))
        self.categories = options.get("categories", {})
        icons = options.get("icons", {})
        if not isinstance(icons, dict) or not isinstance(self.categories, dict) or not all(map(_id, icons)):
            raise ValueError("Invalid notification categories or icons")
        self.icons = {name: _image(config.root, path) for name, path in icons.items()}
        for category, entry in self.categories.items():
            if not _id(category) or not isinstance(entry, dict) or entry.keys() - {"actions", "icons"}:
                raise ValueError("Invalid notification category")
            for field in ("actions", "icons"):
                keys = entry.get(field, [])
                if (not isinstance(keys, list) or not all(map(_id, keys)) or len(set(keys)) != len(keys)
                        or field == "icons" and set(keys) - self.icons.keys()):
                    raise ValueError(f"Invalid notification {field}")


def _installed(config):
    if sys.platform in ("linux", "darwin"):
        try:
            manifest = json.loads((config.root.parent / "manifest.json").read_text(encoding="utf-8"))
            if (manifest["installation"]["identifier"] != config.identifier
                    or manifest["package_id"] != config.package_id
                    or manifest["platform"] != ("macos" if sys.platform == "darwin" else "linux")
                    or "notifications" not in manifest["plugins"]):
                return False
        except (OSError, ValueError, TypeError, KeyError):
            return False
        if sys.platform == "darwin":
            from Foundation import NSBundle
            return str(NSBundle.mainBundle().bundleIdentifier()) == config.identifier
        return True
    if os.name != "nt":
        return False
    import winreg

    key = rf"Software\Classes\AppUserModelId\{config.identifier}"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, key, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as handle:
                owner = Path(winreg.QueryValueEx(handle, "SerpensOwner")[0])
                return owner == config.root.parent and (owner / "manifest.json").is_file()
        except FileNotFoundError:
            continue
    return False


def diagnostics(config):
    settings = Settings(config)
    requirements = {"win32": "Windows NSIS installation", "linux": "Packaged app and freedesktop.Notifications",
                    "darwin": "macOS app with a matching Bundle ID"}
    return {"identity": settings.identifier, "registered": _installed(config),
            "requires": requirements[sys.platform], "start_menu_required": False,
            "categories": sorted(settings.categories), "permission_prompt": sys.platform == "darwin"}


def _database(config):
    from serpens.__main__ import _data_home
    return _data_home() / config.package_id / "notifications" / (scheme(config.identifier) + ".sqlite")


@contextmanager
def _transaction(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=3)
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS notices (category TEXT, id TEXT, action TEXT, "
                       "owner TEXT, token TEXT UNIQUE, expires REAL, claimed INTEGER, PRIMARY KEY(category,id))")
            db.execute("CREATE TABLE IF NOT EXISTS submissions (created REAL)")
            db.execute("DELETE FROM notices WHERE expires<=?", (time.time(),))
            db.execute("DELETE FROM submissions WHERE created<=?", (time.time() - 60,))
            yield db
    finally:
        db.close()


def claim(config, url):
    """Consume an app-issued ticket once, even across process exit or upgrade."""
    if not _installed(config):
        raise ValueError("Notification identity unavailable")
    settings = Settings(config)
    prefix = settings.scheme + "://activate/"
    token = url.removeprefix(prefix)
    if not url.startswith(prefix) or not re.fullmatch("[0-9a-f]{32}", token):
        raise ValueError("Invalid notification URL")
    with _transaction(_database(config)) as db:
        row = db.execute("SELECT category, action FROM notices WHERE token=? AND claimed=0", (token,)).fetchone()
        if not row or row[1] not in settings.categories.get(row[0], {}).get("actions", []):
            raise ValueError("Unknown or expired notification action")
        db.execute("UPDATE notices SET claimed=1 WHERE token=?", (token,))
        return "notification", row[0], token


def _result(state, code=""):
    return {"state": state, "code": code}


def _valid_text(value, limit):
    return isinstance(value, str) and len(value) <= limit and all(
        ch in "\n\t" or 32 <= ord(ch) <= 0x10FFFF and not 0xD800 <= ord(ch) <= 0xDFFF for ch in value)


class Notifications:
    def __init__(self, settings, path, backend):
        self.settings = settings
        self.path = path
        self.backend = backend
        self._owners = WeakKeyDictionary()
        self._actions = {}
        self._lock = Lock()

    def on_action(self, category, callback):
        """Route a category to a trusted synchronous Python handler instead of a WebView."""
        if category not in self.settings.categories or not callable(callback) or inspect.iscoroutinefunction(callback):
            raise ValueError("Expected a declared category and a synchronous notification handler")
        with self._lock:
            if category in self._actions:
                raise ValueError("Notification handler already registered")
            self._actions[category] = callback

        def unregister():
            with self._lock:
                if self._actions.get(category) is callback:
                    del self._actions[category]
        return unregister

    def action_handler(self, category):
        with self._lock:
            return self._actions.get(category)

    def _owner(self, window):
        if window is None:
            return "application"
        with self._lock:
            return self._owners.setdefault(window, secrets.token_hex(16))

    def permission_status(self, category):
        if category not in self.settings.categories:
            return _result("unsupported", "UNKNOWN_CATEGORY")
        if self.backend is None:
            return _result("unsupported", "NOT_INSTALLED")
        return _result(self.backend.status())

    def is_permission_granted(self, category):
        return self.permission_status(category)["state"] == "granted"

    def request_permission(self, category):
        state = self.permission_status(category)
        if state["state"] == "undecided" and hasattr(self.backend, "request"):
            return _result(self.backend.request())
        return state

    def send_notification(self, category, id, title, body="", icon="", action="", *, window=None, on_close=None):
        policy = self.settings.categories.get(category)
        if policy is None:
            return _result("failed", "UNKNOWN_CATEGORY")
        if (not _id(id) or not _valid_text(title, 128) or not title.strip() or not _valid_text(body, 1024)
                or icon and icon not in policy.get("icons", []) or action and action not in policy.get("actions", [])):
            return _result("failed", "INVALID_ARGUMENT")
        permission = self.permission_status(category)
        if permission["state"] in ("denied", "unsupported"):
            return permission
        if permission["state"] == "undecided":
            return _result("failed", "PERMISSION_REQUIRED")
        if action and not getattr(self.backend, "supports_actions", True):
            return _result("unsupported", "ACTIONS_UNAVAILABLE")
        owner = self._owner(window)
        token = secrets.token_hex(16)
        launch = f"{self.settings.scheme}://activate/{token}" if action else ""
        compose = getattr(self.backend, "compose", xml_for)
        content = compose(title, body, self.settings.icons.get(icon), launch, self.settings.quiet)
        key = tag(category, id)

        def dismissed(reason):
            if window is not None:
                window.emit("notifications.closed", {"category": category, "id": id, "reason": reason})
            if on_close:
                try:
                    on_close(reason)
                except Exception:
                    logging.getLogger(__name__).exception("Notification close handler failed")

        try:
            with _transaction(self.path) as db:
                existing = db.execute("SELECT owner FROM notices WHERE category=? AND id=?", (category, id)).fetchone()
                if existing and existing[0] != owner:
                    return _result("failed", "NOT_OWNER")
                if not existing and db.execute("SELECT count(*) FROM notices").fetchone()[0] >= self.settings.capacity:
                    return _result("failed", "QUEUE_FULL")
                if db.execute("SELECT count(*) FROM submissions").fetchone()[0] >= self.settings.per_minute:
                    return _result("failed", "RATE_LIMITED")
                now = time.time()
                expires = now + self.settings.ttl
                db.execute("INSERT OR REPLACE INTO notices VALUES (?,?,?,?,?,?,0)",
                           (category, id, action, owner, token, expires))
                db.execute("INSERT INTO submissions VALUES (?)", (now,))
                self.backend.show(key, content, expires, self.settings.quiet, dismissed, self.settings.capacity)
        except (OSError, sqlite3.Error, ValueError):
            return _result("failed", "SUBMISSION_FAILED")
        return _result("submitted")

    def cancel_notification(self, category, id, *, window=None):
        if not _id(id) or category not in self.settings.categories or self.backend is None:
            return _result("failed", "NOT_FOUND")
        try:
            with _transaction(self.path) as db:
                row = db.execute("SELECT owner FROM notices WHERE category=? AND id=?", (category, id)).fetchone()
                if row is None or row[0] != self._owner(window):
                    return _result("failed", "NOT_OWNER")
                self.backend.cancel(tag(category, id))
                db.execute("DELETE FROM notices WHERE category=? AND id=?", (category, id))
        except (OSError, sqlite3.Error):
            return _result("failed", "CANCEL_FAILED")
        return _result("cancelled")

    def finish(self, item):
        try:
            with _transaction(self.path) as db:
                db.execute("DELETE FROM notices WHERE token=? AND claimed=1", (item["value"],))
        except (OSError, sqlite3.Error):
            logging.getLogger(__name__).warning("Unable to retire claimed notification before expiry")

    def resolve(self, item):
        with _transaction(self.path) as db:
            row = db.execute("SELECT id, action FROM notices WHERE token=? AND category=? AND claimed=1",
                             (item["value"], item["route"])).fetchone()
        if row and row[1] in self.settings.categories.get(item["route"], {}).get("actions", []):
            return {"category": item["route"], "id": row[0], "action": row[1], "requestId": item["requestId"]}
        return None


class Plugin:
    def setup(self, ctx):
        settings = Settings(ctx.config)
        backend = None
        if _installed(ctx.config):
            if sys.platform == "win32":
                backend = Windows(settings.identifier)
            else:
                from serpens.distribution.activation import current
                inbox = current.get()

                def activate(url):
                    if inbox is not None:
                        try:
                            inbox.enqueue([claim(ctx.config, url)])
                        except (OSError, ValueError, sqlite3.Error):
                            logging.getLogger(__name__).warning("Ignoring inactive notification")

                if sys.platform == "darwin":
                    from .macos import UserNotifications
                    backend = UserNotifications(activate)
                else:
                    from .linux import select_backend
                    backend = select_backend(ctx.config, activate)
        if backend:
            ctx.on_close(backend.close)
        service = Notifications(settings, _database(ctx.config), backend)
        ctx.provide(service)
        ctx.bind("notifications.status", service.permission_status)
        ctx.bind("notifications.request", service.request_permission)

        def send(*, context, **args):
            context.check_cancelled()
            return service.send_notification(**args, window=context.window)

        def cancel(*, context, **args):
            context.check_cancelled()
            return service.cancel_notification(**args, window=context.window)

        ctx.bind("notifications.send", send, with_context=True)
        ctx.bind("notifications.cancel", cancel, with_context=True)
