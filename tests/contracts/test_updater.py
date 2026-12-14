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
                              tmp_path, fetch=fetch, on_change=lambda status: changes.append(status["state"]))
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
        assert changes == ["checking", "available", "downloading", "ready"]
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
    path.write_text(settings.replace("= 300", "= false"), encoding="utf-8")
    with pytest.raises(ValueError, match="download_timeout_seconds"):
        updater.Settings.load(path)
