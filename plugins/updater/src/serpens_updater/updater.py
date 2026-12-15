"""Background update checks and verified installer staging."""

import base64
from dataclasses import dataclass
from functools import partial
import hashlib
import logging
from pathlib import Path
import re
import tempfile
from threading import Event, Lock, Thread
import time
import tomllib
from urllib.request import Request

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .manifest import MAX_MANIFEST, SignatureError, https_url, parse_manifest, version_tuple
from .transport import Failure, HTTPSRedirect, fetch_https, remaining, stream

_log = logging.getLogger(__name__)


def snapshot(state, error="", release=None, *, stage="", failure=None, downloaded=0):
    return {"state": state, "error": error, "version": release.version if release else "",
            "notes": release.notes if release else "", "stage": stage,
            "downloadedBytes": downloaded, "totalBytes": release.size if release else 0,
            "reason": failure.reason if failure else "", "httpStatus": failure.status if failure else 0,
            "retryable": bool(failure and failure.retryable)}


@dataclass(frozen=True)
class Settings:
    endpoints: tuple[str, ...]
    public_key: Ed25519PublicKey
    channel: str
    interval_seconds: int
    auto_download: bool
    request_timeout_seconds: int = 10
    manifest_timeout_seconds: int = 30
    download_timeout_seconds: int = 1200
    package_check_timeout_seconds: int = 10
    max_retries: int = 2

    @classmethod
    def load(cls, path: Path):
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        endpoints = data["endpoints"]
        if not isinstance(endpoints, list) or not 1 <= len(endpoints) <= 8:
            raise ValueError("Configure one to eight update endpoints")
        interval = data.get("interval_seconds", 3600)
        auto_download = data.get("auto_download", False)
        channel = data.get("channel", "stable")
        if not isinstance(channel, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", channel):
            raise ValueError("Invalid update channel")
        if type(interval) is not int or not 60 <= interval <= 86400 or type(auto_download) is not bool:
            raise ValueError("Invalid update interval or auto_download setting")
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(data["public_key"], validate=True))
        timeouts = {}
        for name in ("request_timeout_seconds", "manifest_timeout_seconds",
                     "download_timeout_seconds", "package_check_timeout_seconds"):
            value = data.get(name, getattr(cls, name))
            if type(value) is not int or not 1 <= value <= 86400:
                raise ValueError(f"Invalid {name}")
            timeouts[name] = value
        retries = data.get("max_retries", cls.max_retries)
        if type(retries) is not int or not 0 <= retries <= 5:
            raise ValueError("Invalid max_retries")
        return cls(tuple(map(https_url, endpoints)), key, channel, interval, auto_download, max_retries=retries, **timeouts)


class Updater:
    def __init__(self, settings, app_id, current, target, cache, *, fetch=None, on_change=None):
        self.settings = settings
        self.app_id = app_id
        self.current = version_tuple(current)
        self.target = target
        self.cache = cache
        self.fetch = fetch
        self._partial = None
        self.on_change = on_change
        self._operation = Lock()
        self._stop = Event()
        self._thread = None
        self.release = None
        self.ready = None
        self._result = self.result("idle")

    def _fetch(self, url, *, deadline, offset):
        if self.fetch is not None:
            # Custom one-argument transports return a fresh response on retry.
            return self.fetch(url)
        return fetch_https(url, timeout=self.settings.request_timeout_seconds,
                           deadline=deadline, offset=offset)

    def result(self, state, error="", *, stage="", failure=None, downloaded=0):
        release = self.release
        if self.ready or state == "installing":
            downloaded = release.size
        return snapshot(state, error, release, stage=stage, failure=failure, downloaded=downloaded)

    def _set(self, state, error="", *, notify=True, **details):
        result = self.result(state, error, **details)
        changed = result != self._result
        self._result = result
        if changed and notify and self.on_change is not None:
            self.on_change(result.copy())
        return result.copy()

    def status(self):
        return self._result.copy()

    def start(self):
        def poll():
            while not self._stop.is_set():
                result = self.check()
                if self.settings.auto_download and result["state"] == "available":
                    self.download()
                self._stop.wait(self.settings.interval_seconds)

        self._thread = Thread(target=poll, name="serpens-updater", daemon=True)
        self._thread.start()

    def close(self):
        self._stop.set()
        if self._operation.acquire(blocking=False):
            try:
                self._discard()
            finally:
                self._operation.release()

    def _discard(self):
        self._discard_partial()
        if self.ready is not None:
            self._remove(self.ready)
            self.ready = None

    def _discard_partial(self):
        if self._partial is not None:
            file, self._partial = self._partial, None
            try:
                file.close()
            except OSError:
                _log.warning("Could not close an updater staging file")
            self._remove(Path(file.name))

    @staticmethod
    def _remove(path):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            _log.warning("Could not delete an updater staging file")

    def _guard(self, check_cancelled):
        check_cancelled()
        if self._stop.is_set():
            raise Failure("stopped")

    def _backoff(self, attempt, deadline, guard):
        delay = 2 ** attempt
        if delay >= remaining(deadline):
            raise Failure("timeout", True)
        until = time.monotonic() + delay
        while (wait := until - time.monotonic()) > 0:
            guard()
            self._stop.wait(min(0.1, wait))
        guard()
        remaining(deadline)

    def check(self, check_cancelled=lambda: None):
        if not self._operation.acquire(blocking=False):
            return self.result("busy")
        previous = self.status()
        try:
            if self._stop.is_set():
                return previous
            deadline = time.monotonic() + self.settings.manifest_timeout_seconds
            guard = partial(self._guard, check_cancelled)
            self._set("checking", stage="check")
            endpoints = self.settings.endpoints
            for attempt in range(self.settings.max_retries + 1):
                retry = []
                for url in endpoints:
                    try:
                        raw = self._read_manifest(url, deadline, guard)
                        release = parse_manifest(raw, self.settings.public_key, self.app_id,
                                                 self.settings.channel, self.target)
                    except Failure as error:
                        failure = error
                        if error.retryable:
                            retry.append(url)
                        guard()
                        remaining(deadline)
                        continue
                    except ValueError as error:
                        failure = Failure("signature" if isinstance(error, SignatureError) else "manifest")
                        continue
                    guard()
                    remaining(deadline)
                    if release and version_tuple(release.version) <= self.current:
                        release = None
                    if release != self.release:
                        self._discard()
                        self.release = release
                    return self._set("ready" if self.ready else "available" if release else "up_to_date",
                                     downloaded=self._partial.tell() if self._partial else 0)
                if not retry or attempt == self.settings.max_retries:
                    break
                endpoints = retry
                self._backoff(attempt, deadline, guard)
            stage = "verify_manifest" if failure.reason in ("signature", "manifest") else "check"
            return self._set("error", "feed_unavailable", stage=stage, failure=failure)
        except Failure as error:
            return self._set("error", "feed_unavailable", stage="check", failure=error)
        finally:
            if self._result["state"] == "checking":
                self._result = previous
                if self.on_change is not None:
                    self.on_change(previous.copy())
            if self._stop.is_set():
                self._discard()
            self._operation.release()

    def _read_manifest(self, url, deadline, guard):
        raw = bytearray()
        with stream(url, self._fetch, deadline, guard) as ((status, _, size), chunks):
            if status != 200:
                raise Failure("invalid_range")
            for chunk in chunks:
                raw.extend(chunk)
                if len(raw) > MAX_MANIFEST:
                    raise Failure("manifest")
            if size and size.isdecimal() and int(size) > len(raw):
                raise Failure("truncated", True)
        return bytes(raw)

    def _transfer(self, output, deadline, guard):
        release = self.release
        offset = output.tell()
        with stream(release.url, self._fetch, deadline, guard, offset=offset,
                    chunk_size=256 * 1024) as ((status, content_range, _), chunks):
            if status == 206:
                expected = f"bytes {offset}-{release.size - 1}/{release.size}"
                if not offset or content_range != expected:
                    raise Failure("invalid_range")
            elif offset:
                # A server may ignore Range and return the whole artifact.
                output.seek(0)
                output.truncate()
                self._set("downloading", stage="download")
            next_event = 0
            for chunk in chunks:
                length = output.tell() + len(chunk)
                if length > release.size:
                    raise Failure("size_mismatch")
                if output.write(chunk) != len(chunk):
                    raise OSError("Short write")
                now = time.monotonic()
                self._set("downloading", stage="download", downloaded=length, notify=now >= next_event)
                if now >= next_event:
                    next_event = now + 0.2
        if output.tell() != release.size:
            raise Failure("truncated", True)

    def _verify(self, output, deadline, guard):
        self._set("downloading", stage="verify_download", downloaded=self.release.size)
        output.seek(0)
        digest = hashlib.sha256()
        while chunk := output.read(256 * 1024):
            guard()
            remaining(deadline)
            digest.update(chunk)
        if output.tell() != self.release.size:
            raise Failure("size_mismatch")
        if digest.hexdigest() != self.release.sha256:
            raise Failure("digest_mismatch")

    def download(self, check_cancelled=lambda: None):
        if not self._operation.acquire(blocking=False):
            return self.result("busy")
        keep_partial = False
        length = 0
        stage = "download"
        try:
            if self._stop.is_set() or self.release is None:
                return self.result("error", "no_update")
            if self.ready is not None:
                return self._set("ready")
            deadline = time.monotonic() + self.settings.download_timeout_seconds
            guard = partial(self._guard, check_cancelled)
            if self._partial is None:
                suffix = {"windows": ".exe", "linux": ".deb", "macos": ".app.zip"}[self.target.split("-")[0]]
                self.cache.mkdir(parents=True, exist_ok=True, mode=0o700)
                self._partial = tempfile.NamedTemporaryFile(dir=self.cache, prefix=f"{self.release.version}-",
                                                            suffix=suffix, delete=False)
            output = self._partial
            length = output.tell()
            self._set("downloading", stage=stage, downloaded=length)
            for attempt in range(self.settings.max_retries + 1):
                try:
                    self._transfer(output, deadline, guard)
                    break
                except Failure as error:
                    length = output.tell()
                    if not error.retryable or attempt == self.settings.max_retries:
                        raise
                    if length == self.release.size:
                        output.seek(0)
                        output.truncate()
                        length = 0
                    self._set("downloading", stage="retry", failure=error, downloaded=length)
                    self._backoff(attempt, deadline, guard)
            length = self.release.size
            stage = "verify_download"
            self._verify(output, deadline, guard)
            guard()
            remaining(deadline)
            output.close()
            self.ready, self._partial = Path(output.name), None
            return self._set("ready")
        except Failure as error:
            keep_partial = error.retryable and 0 < length < self.release.size
            invalid = error.reason in ("invalid_range", "truncated", "size_mismatch", "digest_mismatch")
            return self._set("error", "invalid_download" if invalid else "download_failed",
                             stage=stage, failure=error, downloaded=length)
        except OSError:
            return self._set("error", "download_failed", stage=stage, failure=Failure("disk"),
                             downloaded=self._result["downloadedBytes"])
        finally:
            if not keep_partial:
                self._discard_partial()
            if self._result["state"] == "downloading":
                self._set("available")
            if self._stop.is_set():
                self._discard()
            self._operation.release()

    def install(self, version, launch, quit_app):
        if not self._operation.acquire(blocking=False):
            return self.result("busy")
        try:
            release, path = self.release, self.ready
            if self._stop.is_set() or path is None or release.version != version:
                return self.result("error", "update_not_ready")
            try:
                with path.open("rb") as file:
                    digest = hashlib.file_digest(file, "sha256").hexdigest()
                size = path.stat().st_size
                if size != release.size or digest != release.sha256:
                    self._discard()
                    return self._set("error", "invalid_download", stage="verify_download",
                                     failure=Failure("size_mismatch" if size != release.size else "digest_mismatch"))
                launch(path, release)
            except OSError:
                return self._set("error", "install_unavailable", stage="install", failure=Failure("install"))
            self._stop.set()
            self.ready = None  # Ownership passed to the installer.
            quit_app()
            return self._set("installing")
        finally:
            self._operation.release()
