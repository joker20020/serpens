"""Bounded HTTPS reads and public, URL-free failure classifications."""

from contextlib import contextmanager
from http.client import HTTPException, IncompleteRead
import logging
from queue import Empty, Full, Queue
import ssl
from threading import Event, Thread
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .manifest import https_url

_log = logging.getLogger(__name__)


class Failure(Exception):
    def __init__(self, reason, retryable=False, status=0):
        super().__init__(reason)
        self.reason = reason
        self.retryable = retryable
        self.status = status


def remaining(deadline):
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise Failure("timeout", True)
    return seconds


class HTTPSRedirect(HTTPRedirectHandler):
    def __init__(self, deadline=None):
        self.deadline = deadline

    def https_request(self, request):
        if self.deadline is not None:
            request.timeout = min(request.timeout, remaining(self.deadline))
        return request

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        https_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_https(url, *, timeout, deadline, offset):
    headers = {"User-Agent": "Serpens-Updater/1", "Accept-Encoding": "identity"}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    request = Request(https_url(url), headers=headers)
    return build_opener(HTTPSRedirect(deadline)).open(request, timeout=min(timeout, remaining(deadline)))


def _http_error(status):
    return Failure("http", status in (408, 429, 500, 502, 503, 504), status)


def _failure(error):
    if isinstance(error, Failure):
        return error
    if isinstance(error, HTTPError):
        error.close()
        return _http_error(error.code)
    if isinstance(error, URLError):
        error = error.reason
    if isinstance(error, TimeoutError):
        return Failure("timeout", True)
    if isinstance(error, ssl.SSLError):
        return Failure("tls", isinstance(error, (ssl.SSLEOFError, ssl.SSLZeroReturnError)))
    if isinstance(error, IncompleteRead):
        return Failure("truncated", True)
    if isinstance(error, ValueError):
        return Failure("invalid_url")
    return Failure("network", True)


@contextmanager
def stream(url, fetch, deadline, check_cancelled, *, offset=0, chunk_size=65536):
    # Socket timeouts alone don't bound DNS, redirects or slow trickles. Keep
    # the reader away from updater state and disk so a late read is harmless.
    queue = Queue(maxsize=2)
    stopped = Event()

    def send(item):
        while not stopped.is_set():
            try:
                queue.put(item, timeout=0.1)
                return True
            except Full:
                pass
        return False

    def read():
        try:
            with fetch(url, deadline=deadline, offset=offset) as response:
                status = getattr(response, "status", 200)
                if status not in (200, 206):
                    raise _http_error(status)
                headers = getattr(response, "headers", {})
                if not send((status, headers.get("Content-Range", ""), headers.get("Content-Length"))):
                    return
                while not stopped.is_set():
                    remaining(deadline)
                    chunk = response.read1(chunk_size)
                    if not chunk:
                        break
                    if not send(chunk):
                        return
            send(None)
        except (HTTPException, OSError, ValueError, Failure) as error:
            cause = error.reason if isinstance(error, URLError) else error
            _log.warning("Update request to %s failed (%s)", urlsplit(url).hostname, type(cause).__name__)
            send(_failure(error))
        except Exception as error:
            send(error)

    def receive():
        while True:
            check_cancelled()
            try:
                item = queue.get(timeout=min(0.1, remaining(deadline)))
            except Empty:
                continue
            check_cancelled()
            remaining(deadline)
            if isinstance(item, Exception):
                raise item
            if item is None:
                return
            yield item

    check_cancelled()
    remaining(deadline)
    Thread(target=read, name="serpens-update-reader", daemon=True).start()
    try:
        messages = receive()
        yield next(messages), messages
    finally:
        stopped.set()
