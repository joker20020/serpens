from base64 import b64encode
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Event

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest


@pytest.fixture
def updater_modules(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2] / "plugins/updater/src"))
    from serpens_updater import manifest, updater

    return manifest, updater


@pytest.fixture
def release():
    key = Ed25519PrivateKey.generate()
    data = b"signed installer bytes"
    payload = {
        "schema": 1, "app": "notes-app", "channel": "stable", "version": "1.10.0",
        "notes": "Sample release",
        "artifacts": {"windows-x86_64-isolation": {
            "url": "https://download.example/setup.exe",
            "sha256": hashlib.sha256(data).hexdigest(), "size": len(data),
        }},
    }
    return key, payload, data


def test_manifest_signature_binds_release_and_target(updater_modules, release):
    manifest, _ = updater_modules
    key, payload, _ = release
    raw = manifest.sign_manifest(payload, key)
    assert manifest.parse_manifest(raw, key.public_key(), "notes-app", "stable",
                                   "windows-x86_64-isolation").version == "1.10.0"
    assert manifest.parse_manifest(raw, key.public_key(), "notes-app", "stable",
                                   "windows-x86_64-brownfield") is None
    tampered = json.loads(raw)
    tampered["release"]["version"] = "9.0.0"
    with pytest.raises(ValueError, match="signature"):
        manifest.parse_manifest(json.dumps(tampered).encode(), key.public_key(),
                                "notes-app", "stable", "windows-x86_64-isolation")
    with pytest.raises(ValueError, match="app"):
        manifest.parse_manifest(raw, key.public_key(), "other-app", "stable",
                                "windows-x86_64-isolation")


def test_versions_are_compared_numerically_and_bad_download_is_discarded(updater_modules, release, tmp_path):
    manifest, updater = updater_modules
    key, payload, data = release
    feed = "https://updates.example/latest.json"
    settings = updater.Settings((feed,), key.public_key(), "stable", 3600, False)
    responses = {feed: manifest.sign_manifest(payload, key),
                 payload["artifacts"]["windows-x86_64-isolation"]["url"]: b"x" * len(data)}
    service = updater.Updater(settings, "notes-app", "1.9.0", "windows-x86_64-isolation",
                              tmp_path, fetch=lambda url: BytesIO(responses[url]))
    assert service.check()["state"] == "available"
    assert service.download()["error"] == "invalid_download"
    assert list(tmp_path.iterdir()) == []
    responses[payload["artifacts"]["windows-x86_64-isolation"]["url"]] = data
    assert service.download()["state"] == "ready"
    assert service.ready.read_bytes() == data
    newer = updater.Updater(settings, "notes-app", "2.0.0", "windows-x86_64-isolation",
                            tmp_path, fetch=lambda url: BytesIO(responses[url]))
    assert newer.check()["state"] == "up_to_date"


def test_reject_plain_http_and_duplicate_signatures(updater_modules, release):
    manifest, _ = updater_modules
    key, payload, _ = release
    raw = manifest.sign_manifest(payload, key)
    payload["artifacts"]["windows-x86_64-isolation"]["url"] = "http://download.example/setup.exe"
    with pytest.raises(ValueError, match="HTTPS"):
        manifest.sign_manifest(payload, key)
    duplicate = raw[:-1] + b', "signature":"' + b64encode(b"ignored") + b'"}'
    with pytest.raises(ValueError, match="Duplicate"):
        manifest.parse_manifest(duplicate, key.public_key(), "notes-app", "stable",
                                "windows-x86_64-isolation")


def test_background_check_fails_over_and_downloads(updater_modules, release, tmp_path, monkeypatch):
    manifest, updater = updater_modules
    key, payload, data = release
    first, mirror = "https://primary.example/latest.json", "https://mirror.example/latest.json"
    artifact = payload["artifacts"]["windows-x86_64-isolation"]["url"]
    responses = {mirror: manifest.sign_manifest(payload, key), artifact: data}
    visited = []

    def fetch(url):
        visited.append(url)
        if url == first:
            raise OSError("First feed offline")
        return BytesIO(responses[url])

    settings = updater.Settings((first, mirror), key.public_key(), "stable", 3600, True)
    changes = []
    service = updater.Updater(settings, "notes-app", "1.9.0", "windows-x86_64-isolation",
                              tmp_path, fetch=fetch, on_change=changes.append)
    completed = Event()
    download = service.download

    def background_download():
        result = download()
        completed.set()
        return result

    monkeypatch.setattr(service, "download", background_download)
    service.start()
    try:
        assert completed.wait(5)
        assert visited == [first, mirror, artifact]
        assert service.status()["state"] == "ready"
        assert [(s["state"], s["stage"]) for s in changes] == [
            ("checking", "check"), ("available", ""), ("downloading", "download"),
            ("downloading", "download"), ("downloading", "verify_download"), ("ready", "")]
        assert changes[-1]["downloadedBytes"] == changes[-1]["totalBytes"] == len(data)
    finally:
        service.close()
    assert list(tmp_path.iterdir()) == []


def test_install_checks_version_and_detects_modified_staging(updater_modules, release, tmp_path):
    manifest, updater = updater_modules
    key, payload, data = release
    feed = "https://updates.example/latest.json"
    settings = updater.Settings((feed,), key.public_key(), "stable", 3600, False)
    service = updater.Updater(settings, "notes-app", "1.9.0", "windows-x86_64-isolation",
                              tmp_path, fetch=lambda url: BytesIO(manifest.sign_manifest(payload, key)
                                                                 if url == feed else data))
    service.check()
    service.download()
    launched = []
    quit_requests = []

    def launch(path, update):
        assert path.read_bytes() == data
        launched.append(update.version)

    def quit_app():
        quit_requests.append(True)

    assert service.install("1.9.0", launch, quit_app)["error"] == "update_not_ready"
    service.ready.write_bytes(b"tampered")
    assert service.install("1.10.0", launch, quit_app)["error"] == "invalid_download"
    assert not launched and not quit_requests and not list(tmp_path.iterdir())
    service.download()
    assert service.install("1.10.0", launch, quit_app)["state"] == "installing"
    assert launched == ["1.10.0"] and quit_requests == [True]


def test_https_redirect_cannot_downgrade_to_http(updater_modules):
    _, updater = updater_modules
    with pytest.raises(ValueError, match="HTTPS"):
        updater.HTTPSRedirect().redirect_request(
            updater.Request("https://example.com/latest.json"), None, 302, "", {},
            "http://example.com/latest.json",
        )


@pytest.mark.parametrize("archive_matches", [True, False])
def test_linux_handoff_verifies_staging_before_elevation(updater_modules, monkeypatch, tmp_path, archive_matches):
    from serpens_updater import linux_install

    archive = tmp_path / "update.deb"
    archive.write_bytes(b"valid bytes" if archive_matches else b"changed")
    digest = hashlib.sha256(b"valid bytes").hexdigest()
    parent = os.open(os.devnull, os.O_RDONLY)

    class Done:
        def register(self, fd, events):
            assert fd == parent

        def poll(self, timeout):
            assert timeout == 43000
            return [(parent, linux_install.select.POLLIN)]

    monkeypatch.setattr(linux_install.select, "poll", Done, raising=False)
    monkeypatch.setattr(linux_install.select, "POLLIN", 1, raising=False)
    monkeypatch.setattr(sys, "argv", ["helper", str(parent), "my-notes", "1.0.0", str(archive), digest, "43000"])
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, stdout="1.0.0")

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(subprocess, "Popen", lambda args, **kwargs: calls.append(args))
    assert linux_install.main() == (0 if archive_matches else 1)
    assert calls[0] == ["/usr/bin/dpkg-query", "-W", "-f=${Version}", "my-notes"]
    assert calls[-1] == ["/usr/bin/my-notes"]
    assert calls[1:-1] == (
        [["/usr/bin/pkexec", "/usr/bin/apt-get", "--no-remove", "-y", "install", str(archive)]]
        if archive_matches else []
    )
    assert not archive.exists()


def test_updater_timeouts_are_configurable_and_validated(updater_modules, release, tmp_path):
    _, updater = updater_modules
    key, _, _ = release
    path = tmp_path / "updater.toml"
    settings = f"""
endpoints = ["https://updates.example/app.json"]
public_key = "{b64encode(key.public_key().public_bytes_raw()).decode()}"
request_timeout_seconds = 7
manifest_timeout_seconds = 15
download_timeout_seconds = 300
"""
    path.write_text(settings, encoding="utf-8")
    loaded = updater.Settings.load(path)
    assert loaded.request_timeout_seconds == 7
    assert loaded.manifest_timeout_seconds == 15
    assert loaded.download_timeout_seconds == 300
    assert loaded.max_retries == 2
    path.write_text(settings + "max_retries = 0", encoding="utf-8")
    assert updater.Settings.load(path).max_retries == 0
    for value in ("true", "-1", "6"):
        path.write_text(settings + f"max_retries = {value}", encoding="utf-8")
        with pytest.raises(ValueError, match="max_retries"):
            updater.Settings.load(path)
    path.write_text(settings.replace("= 300", "= false"), encoding="utf-8")
    with pytest.raises(ValueError, match="download_timeout_seconds"):
        updater.Settings.load(path)


class Response(BytesIO):
    def __init__(self, data, status=200, **headers):
        super().__init__(data)
        self.status = status
        self.headers = headers


@pytest.fixture
def signed_service(updater_modules, release, tmp_path, monkeypatch):
    """Exercise the real Request construction with a deterministic HTTPS opener."""
    from serpens_updater import transport

    manifest, updater = updater_modules
    key, payload, data = release
    feed = "https://updates.example/latest.json?secret=private"
    requests = []
    responses = []
    changes = []

    class Opener:
        def open(self, request, timeout):
            requests.append((request, timeout))
            response = responses.pop(0)
            if isinstance(response, Exception):
                raise response
            return response

    monkeypatch.setattr(transport, "build_opener", lambda handler: Opener())

    def create(mode="isolation", **options):
        target = "windows-x86_64-" + mode
        payload["artifacts"][target] = payload["artifacts"]["windows-x86_64-isolation"]
        responses.append(Response(manifest.sign_manifest(payload, key)))
        settings = updater.Settings((feed,), key.public_key(), "stable", 3600, False, **options)
        client = updater.Updater(settings, "notes-app", "1.0.0", target, tmp_path, on_change=changes.append)
        return client, responses, requests, changes, data

    return create


@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
def test_retry_resume_progress_and_schema(signed_service, mode, monkeypatch):
    import tomllib
    from serpens.plugins import _schema

    client, responses, requests, changes, data = signed_service(mode)
    backoffs = []
    monkeypatch.setattr(client, "_backoff", lambda attempt, *_: backoffs.append(attempt))
    half = len(data) // 2
    responses.extend([Response(data[:half]), TimeoutError(), Response(
        data[half:], 206, **{"Content-Range": f"bytes {half}-{len(data) - 1}/{len(data)}"})])
    assert client.check()["state"] == "available"
    assert client.download()["state"] == "ready"
    assert backoffs == [0, 1]
    assert client.ready.read_bytes() == data
    assert [r.get_header("Range") for r, _ in requests] == [None, None, f"bytes={half}-", f"bytes={half}-"]
    assert [(s["reason"], s["downloadedBytes"]) for s in changes if s["stage"] == "retry"] == [
        ("truncated", half), ("timeout", half)]
    assert changes[-2]["stage"] == "verify_download"
    assert changes[-1] == client.status()
    descriptor = Path(__file__).parents[2] / "plugins/updater/src/serpens_updater/serpens-plugin.toml"
    schema = tomllib.loads(descriptor.read_text(encoding="utf-8"))
    for result in changes:
        fields = {name: type(value) for name, value in result.items()}
        for command in schema["commands"].values():
            assert _schema(command["output"]) == fields
        assert _schema(schema["events"]["updater.changed"]["payload"]) == dict(fields, channel=str)
    client.close()


@pytest.mark.parametrize("response_kind", ["full", "wrong_range", "wrong_hash", "oversize"])
def test_manual_resume_fallback_and_integrity(signed_service, response_kind, tmp_path):
    client, responses, requests, _, data = signed_service(max_retries=0)
    client.check()
    responses.append(Response(data[:3]))
    result = client.download()
    assert result["error"] == "invalid_download" and result["reason"] == "truncated"
    assert result["retryable"] and result["downloadedBytes"] == 3
    valid = f"bytes 3-{len(data) - 1}/{len(data)}"
    responses.append({
        "full": Response(data),
        "wrong_range": Response(data[3:], 206, **{"Content-Range": "bytes 3-8/9"}),
        "wrong_hash": Response(b"x" * (len(data) - 3), 206, **{"Content-Range": valid}),
        "oversize": Response(data + b"x"),
    }[response_kind])
    result = client.download()
    assert requests[-1][0].get_header("Range") == "bytes=3-"
    if response_kind == "full":
        assert result["state"] == "ready" and client.ready.read_bytes() == data
    else:
        assert result["reason"] == {"wrong_range": "invalid_range", "wrong_hash": "digest_mismatch",
                                    "oversize": "size_mismatch"}[response_kind]
        assert not result["retryable"] and not list(tmp_path.iterdir())
        assert client.ready is None
    client.close()


def test_partial_bound_to_signed_release_and_cleared_on_close(signed_service, updater_modules, release, tmp_path):
    client, responses, requests, _, data = signed_service(max_retries=0)
    manifest, _ = updater_modules
    key, payload, _ = release
    client.check()
    responses.append(Response(data[:3]))
    assert client.download()["reason"] == "truncated"
    payload["artifacts"][client.target]["sha256"] = "0" * 64
    responses.extend([Response(manifest.sign_manifest(payload, key)), Response(data[:1])])
    assert client.check()["downloadedBytes"] == 0
    assert not list(tmp_path.iterdir())
    assert client.download()["reason"] == "truncated"
    assert requests[-1][0].get_header("Range") is None
    client.close()
    assert not list(tmp_path.iterdir())


def test_feed_diagnostics_and_redaction(signed_service, caplog):
    import ssl
    from urllib.error import HTTPError, URLError

    client, responses, _, _, _ = signed_service(max_retries=0)
    tampered = responses.pop().getvalue().replace(b"1.10.0", b"1.11.0")
    feed = client.settings.endpoints[0]
    for error, reason, retryable, status in [
        (TimeoutError(feed), "timeout", True, 0),
        (URLError(ssl.SSLEOFError(feed)), "tls", True, 0),
        (URLError(ssl.SSLCertVerificationError(feed)), "tls", False, 0),
        (URLError(ConnectionResetError(feed)), "network", True, 0),
        (HTTPError(feed, 503, feed, {}, None), "http", True, 503),
        (HTTPError(feed, 403, feed, {}, None), "http", False, 403),
        (Response(b"not json"), "manifest", False, 0),
        (Response(tampered), "signature", False, 0),
    ]:
        responses.append(error)
        result = client.check()
        assert result["error"] == "feed_unavailable"
        assert result["stage"] == ("verify_manifest" if reason in ("manifest", "signature") else "check")
        assert (result["reason"], result["retryable"], result["httpStatus"]) == (reason, retryable, status)
        assert "private" not in str(result)
    assert "updates.example" in caplog.text and "SSLEOFError" in caplog.text
    assert "private" not in caplog.text and "latest.json" not in caplog.text


def test_disk_failure_and_digest_failure_do_not_retry(signed_service, tmp_path):
    client, responses, requests, _, data = signed_service()
    client.check()
    client.cache = tmp_path / "file"
    client.cache.touch()
    result = client.download()
    assert result["reason"] == "disk" and not result["retryable"]
    client.cache = tmp_path
    responses.append(Response(b"x" * len(data)))
    result = client.download()
    assert result["reason"] == "digest_mismatch" and not result["retryable"]
    assert len(requests) == 2 and client.ready is None


def test_retry_limits_permanent_errors_and_shared_deadline(signed_service, monkeypatch):
    client, responses, requests, _, _ = signed_service(manifest_timeout_seconds=3)
    manifest = responses.pop().getvalue()
    delays = []
    monkeypatch.setattr(client, "_backoff", lambda attempt, *_: delays.append(attempt))
    responses.extend([Response(b"", 503), Response(b"", 429), Response(b"", 503)])
    result = client.check()
    assert result["httpStatus"] == 503 and result["retryable"]
    assert delays == [0, 1] and len(requests) == 3
    assert 0 < requests[-1][1] <= requests[0][1] <= 3
    responses.append(Response(manifest.replace(b"1.10.0", b"1.11.0")))
    assert client.check()["reason"] == "signature"
    assert len(requests) == 4 and delays == [0, 1]
    responses.extend([TimeoutError(), Response(manifest), Response(b"", 404)])
    assert client.check()["state"] == "available"
    result = client.download()
    assert result["error"] == "download_failed" and result["httpStatus"] == 404
    assert not result["retryable"] and len(requests) == 7 and delays == [0, 1, 0]


def test_check_deadline_includes_blocking_open_and_mirrors(signed_service, monkeypatch):
    from dataclasses import replace
    import time

    client, _, _, _, _ = signed_service(manifest_timeout_seconds=1)
    client.settings = replace(client.settings, endpoints=client.settings.endpoints * 2)
    unblock = Event()
    opened = []

    def slow_open(url):
        opened.append(url)
        unblock.wait(5)
        return BytesIO(b"{}")

    client.fetch = slow_open
    started = time.monotonic()
    try:
        assert client.check()["reason"] == "timeout"
        assert time.monotonic() - started < 3
        assert len(opened) == 1
    finally:
        unblock.set()


def test_progress_snapshot_and_cancel_while_blocked(signed_service, tmp_path):
    from concurrent.futures import CancelledError, ThreadPoolExecutor

    client, responses, _, changes, data = signed_service()
    client.check()
    cancel, unblock, progress = Event(), Event(), Event()

    class Slow(Response):
        def read1(self, size):
            if self.tell():
                unblock.wait(5)
            return super().read1(3)

    def guard():
        if cancel.is_set():
            raise CancelledError

    def changed(result):
        changes.append(result)
        if result["downloadedBytes"]:
            progress.set()

    client.on_change = changed
    responses.append(Slow(data))
    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(client.download, guard)
        try:
            assert progress.wait(2)
            assert client.status()["downloadedBytes"] == 3
            assert client.status()["totalBytes"] == len(data)
            assert client.check()["state"] == "busy"
            cancel.set()
            with pytest.raises(CancelledError):
                job.result(2)
            assert client.status()["state"] == "available"
            assert not list(tmp_path.iterdir())
        finally:
            unblock.set()
