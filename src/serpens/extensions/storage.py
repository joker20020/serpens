"""Per-application file trees, durable approvals, stores, named SQL operations and encrypted records."""

from base64 import b64decode, b64encode
from hashlib import sha256
import json
import os
import sqlite3
from threading import Event, Thread

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from .base import Service, Refused, atomic, child, database, identifier


def _key(value):
    if not isinstance(value, str) or not 0 < len(value) <= 256:
        raise Refused("INVALID_KEY")
    return value


class PersistedScope(Service):
    """Only trusted Python code can grant access. Static IPC grants remain mandatory."""
    def _change(self, scope, value=None):
        self.setting(scope)
        with database(self.data / "scopes.sqlite") as db:
            db.execute("CREATE TABLE IF NOT EXISTS approvals (name TEXT PRIMARY KEY)")
            if value is True:
                db.execute("INSERT OR IGNORE INTO approvals VALUES (?)", (scope,))
            elif value is False:
                db.execute("DELETE FROM approvals WHERE name=?", (scope,))
            return bool(db.execute("SELECT 1 FROM approvals WHERE name=?", (scope,)).fetchone())

    def grant(self, scope):
        return self._change(scope, True)

    def revoke(self, scope, ctx):
        return {"approved": self._change(scope, False)}

    def status(self, scope, ctx):
        return {"approved": self._change(scope)}


class FileSystem(Service):
    def __init__(self, name, config):
        super().__init__(name, config)
        self.watchers = {}

    def _root(self, scope):
        if scope in self.options.get("require_approval", []):
            if (("persistedscope", "serpens-persistedscope") not in self.config.plugins
                    or not PersistedScope("persistedscope", self.config)._change(scope)):
                raise Refused("APPROVAL_REQUIRED")
        return self.directory(scope)

    def read(self, scope, ctx, path, binary=False):
        target = child(self._root(scope), path)
        with target.open("rb") as stream:
            data = stream.read(40961)
        if len(data) > 40960:
            raise Refused("TOO_LARGE")
        return {"data": b64encode(data).decode("ascii") if binary else data.decode()}

    def write(self, scope, ctx, path, data, binary=False):
        if not isinstance(data, str):
            raise Refused("INVALID_ARGUMENT")
        raw = b64decode(data, validate=True) if binary else data.encode()
        if len(raw) > 40960:
            raise Refused("TOO_LARGE")
        atomic(child(self._root(scope), path), raw)
        return {"bytes": len(raw)}

    def list(self, scope, ctx, path=""):
        folder = self._root(scope)
        if path:
            folder = child(folder, path)
        entries = []
        for p in folder.iterdir():
            if len(entries) >= 512:
                raise Refused("TOO_LARGE")
            entries.append(p.name)
        return {"entries": sorted(entries)}

    def mkdir(self, scope, ctx, path):
        child(self._root(scope), path).mkdir(parents=True, exist_ok=True)
        return {}

    def remove(self, scope, ctx, path):
        target = child(self._root(scope), path)
        if target.is_dir():
            target.rmdir()
        else:
            target.unlink()
        return {}

    def _stop(self, key):
        with self._mutex:
            stop = self.watchers.pop(key, None)
            if stop:
                stop.set()

    def _stop_document(self, window):
        with self._mutex:
            for key in tuple(self.watchers):
                if key[0] is window:
                    self._stop(key)

    def watch(self, scope, ctx, path):
        if not ctx.window:
            raise Refused("NO_WINDOW")
        key = (ctx.window, scope, path)
        stop = Event()

        def revision():
            target = child(self._root(scope), path)
            try:
                info = target.stat()
                return (info.st_mtime_ns, info.st_size, info.st_ino)
            except FileNotFoundError:
                return None

        def poll(last):
            try:
                while not stop.wait(0.25):
                    current = revision()
                    if last != current and not stop.is_set():
                        ctx.window.emit("fs.changed", {"scope": scope, "value": {
                            "path": path, "exists": current is not None}})
                    last = current
            except (Refused, OSError):
                return
            finally:
                with self._mutex:
                    if self.watchers.get(key) is stop:
                        del self.watchers[key]

        initial = revision()
        with self._mutex:
            if self.closed or len(self.watchers) >= 16 or key in self.watchers:
                raise Refused("BUSY")
            self.watchers[key] = stop
        try:
            self.on_document_close(ctx.window, self._stop_document)
            ctx.check_cancelled()
            Thread(target=poll, args=(initial,), daemon=True, name="serpens-watch").start()
        except BaseException:
            self._stop(key)
            raise
        return {}

    def unwatch(self, scope, ctx, path):
        self._stop((ctx.window, scope, path))
        return {}

    def close(self):
        with self._mutex:
            super().close()
            for key in tuple(self.watchers):
                self._stop(key)


class Store(Service):
    def _access(self, scope, ctx, operation, key=None, value=None):
        with database(self.directory(scope) / "store.sqlite") as db:
            db.execute("CREATE TABLE IF NOT EXISTS items (name TEXT PRIMARY KEY, value TEXT)")
            if operation == "keys":
                items = db.execute("SELECT name FROM items ORDER BY name LIMIT 513").fetchall()
                if len(items) > 512:
                    raise Refused("TOO_LARGE")
                return {"keys": [row[0] for row in items]}
            _key(key)
            if operation == "get":
                row = db.execute("SELECT value FROM items WHERE name=?", (key,)).fetchone()
                return {"found": bool(row), "data": json.loads(row[0]) if row else None}
            if operation == "set":
                db.execute("INSERT OR REPLACE INTO items VALUES (?,?)", (key, json.dumps(value, allow_nan=False)))
            else:
                db.execute("DELETE FROM items WHERE name=?", (key,))
        if ctx.app:
            ctx.app.emit("store.changed", {"scope": scope, "value": {"key": key, "operation": operation}})
        return {}

    def get(self, scope, ctx, key):
        return self._access(scope, ctx, "get", key)

    def keys(self, scope, ctx):
        return self._access(scope, ctx, "keys")

    def set(self, scope, ctx, key, value):
        return self._access(scope, ctx, "set", key, value)

    def delete(self, scope, ctx, key):
        return self._access(scope, ctx, "delete", key)


class SQL(Service):
    """The scope selects one fixed SQL statement. Only positional data crosses IPC."""
    def execute(self, scope, ctx, params):
        spec = self.setting(scope)
        name = identifier(spec["database"])
        if not isinstance(params, list):
            raise Refused("INVALID_ARGUMENT")
        migrations = self.options.get("migrations", {}).get(name, [])
        with database(self.directory(name) / "data.sqlite") as db:
            db.set_progress_handler(lambda: int(ctx.cancelled), 1000)
            db.execute("CREATE TABLE IF NOT EXISTS serpens_migrations (version INTEGER PRIMARY KEY, digest TEXT)")
            previous = [row[0] for row in db.execute("SELECT digest FROM serpens_migrations ORDER BY version")]
            hashes = [sha256(statement.encode()).hexdigest() for statement in migrations]
            if hashes[:len(previous)] != previous:
                raise Refused("MIGRATION_MISMATCH")
            db.set_authorizer(lambda op, *_: sqlite3.SQLITE_DENY if op in (
                sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH, sqlite3.SQLITE_PRAGMA,
                sqlite3.SQLITE_SAVEPOINT) else sqlite3.SQLITE_OK)
            try:
                for version in range(len(previous), len(migrations)):
                    db.execute(migrations[version])
                    db.execute("INSERT INTO serpens_migrations VALUES (?,?)", (version + 1, hashes[version]))
                result = db.execute(spec["statement"], params)
                columns = [entry[0] for entry in result.description or ()]
                rows = result.fetchmany(513)
                if len(rows) > 512:
                    raise Refused("TOO_LARGE")
                ctx.check_cancelled()
                return {"columns": columns, "rows": rows, "changes": max(0, result.rowcount)}
            finally:
                db.set_authorizer(None)


class Vault(Service):
    """AES-GCM vault. Each unlock is performed in Python, never by the renderer."""
    def __init__(self, name, config):
        super().__init__(name, config)
        self._keys = {}

    def _save(self, scope, key, salt, data):
        nonce = os.urandom(12)
        payload = json.dumps(data, allow_nan=False).encode()
        cipher = key.encrypt(nonce, payload, scope.encode())
        atomic(self.directory(scope) / "vault.bin", salt + nonce + cipher)

    def _load(self, scope, key):
        raw = (self.directory(scope) / "vault.bin").read_bytes()
        if len(raw) < 44:
            raise Refused("INVALID_VAULT")
        try:
            return raw[:16], json.loads(key.decrypt(raw[16:28], raw[28:], scope.encode()))
        except InvalidTag:
            raise Refused("INVALID_VAULT") from None

    def unlock(self, scope, password):
        if not isinstance(password, bytes) or not password:
            raise ValueError("A nonempty byte password is required")
        with self._mutex:
            if self.closed:
                raise Refused("CLOSED")
            self._keys.pop(scope, None)
            path = self.directory(scope) / "vault.bin"
            exists = path.exists()
            salt = path.read_bytes()[:16] if exists else os.urandom(16)
            key = AESGCM(Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(password))
            if exists:
                self._load(scope, key)
            else:
                self._save(scope, key, salt, {})
            self._keys[scope] = key

    def _access(self, scope, operation, key, value=None):
        with self._mutex:
            if scope not in self._keys:
                raise Refused("LOCKED")
            _key(key)
            cipher = self._keys[scope]
            salt, data = self._load(scope, cipher)
            if operation == "get":
                return {"found": key in data, "data": data.get(key)}
            if operation == "set":
                data[key] = value
            else:
                data.pop(key, None)
            self._save(scope, cipher, salt, data)
            return {}

    def get(self, scope, ctx, key):
        return self._access(scope, "get", key)

    def set(self, scope, ctx, key, value):
        return self._access(scope, "set", key, value)

    def delete(self, scope, ctx, key):
        return self._access(scope, "delete", key)

    def status(self, scope, ctx):
        with self._mutex:
            return {"locked": scope not in self._keys}

    def lock(self, scope, ctx):
        with self._mutex:
            self._keys.pop(scope, None)
            return {}

    def close(self):
        with self._mutex:
            self._keys.clear()
            super().close()
