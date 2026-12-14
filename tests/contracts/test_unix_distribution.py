"""Portable tests of package metadata, scoped activation and native adapter policy."""

import asyncio
from concurrent.futures import Future
from hashlib import sha256
import json
import os
from pathlib import Path
import plistlib
import tarfile
from threading import RLock
from types import SimpleNamespace as NS
from xml.etree import ElementTree as ET

import pytest

from serpens.activation import Inbox
from serpens.build_deb import _notification_service, _write_metadata
from serpens.config import ProjectConfig
from serpens.distribution import activation
from serpens.distribution.linux import _layout, _portable, build_linux
from serpens.distribution.macos import _metadata, _resources
from serpens.scaffold import create_project


ROOT = Path(__file__).parents[2]


@pytest.fixture
def project(tmp_path):
    app = create_project(tmp_path / "unix-smoke", template="vanilla", desktop_only=False,
                         framework_wheel=None, npm_cli=None) / "src-serpens"
    settings = app / "serpens.toml"
    original = settings.read_text(encoding="utf-8")
    settings.write_text(original.replace("[app]", '[app]\nidentifier = "org.example.Desktop"') + """
[app.activation]
single_instance = true
[build.localized_names]
zh-CN = "示例"
en-US = "Example"
[build.license]
default = "terms.txt"
localized = { zh-CN = "许可.txt" }
require_acceptance = true
[[build.file_associations]]
id = "note"
extensions = ["ntest", "ntest2"]
name = "Notes <&>"
mime = "application/x-notetest"
[[build.protocols]]
id = "open"
schemes = ["test-notes"]
hosts = ["open"]
""", encoding="utf-8")
    (app / "terms.txt").write_bytes(b"terms")
    (app / "许可.txt").write_bytes("许可".encode())
    return ProjectConfig.load(app)


def test_names_license_uti_protocol_and_mime(project, tmp_path):
    import shutil

    target = tmp_path / "staging"
    shutil.copytree(project.root, target / "opt/unix-smoke/app")
    _write_metadata(target, project.package_id, project.version, project.title, None, project.build)
    share = target / "usr/share"
    desktop = (share / "applications/unix-smoke.desktop").read_text(encoding="utf-8")
    assert "Exec=/usr/bin/unix-smoke --serpens-open desktop %U\n" in desktop
    assert "Name[zh_CN]=示例" in desktop and "Name[en_US]=Example" in desktop
    assert "MimeType=application/x-notetest;x-scheme-handler/test-notes;" in desktop
    mime = ET.parse(share / "mime/packages/unix-smoke.xml")
    assert mime.find(".//{*}comment").text == "Notes <&>"
    assert [node.get("pattern") for node in mime.findall(".//{*}glob")] == ["*.ntest", "*.ntest2"]
    assert (share / "doc/unix-smoke/copyright.zh-CN").read_bytes() == "许可".encode()

    app = target / "opt/unix-smoke"
    (app / "manifest.json").write_text(json.dumps({
        "installation": project.installation("deb"), "plugins": ["notifications"]}))
    _notification_service(target, app, project.package_id)
    assert (share / "dbus-1/services/org.example.Desktop.service").read_text() == (
        "[D-BUS Service]\nName=org.example.Desktop\nExec=/usr/bin/unix-smoke\n")
    hidden = (share / "applications/org.example.Desktop.desktop").read_text(encoding="utf-8")
    assert "NoDisplay=true" in hidden and "DBusActivatable=true" in hidden and "MimeType=" not in hidden

    metadata = plistlib.loads(plistlib.dumps(_metadata(project)))
    assert metadata["CFBundleIdentifier"] == project.identifier
    assert metadata["CFBundleURLTypes"][0]["CFBundleURLSchemes"] == ["test-notes"]
    doc = metadata["CFBundleDocumentTypes"][0]
    item = metadata["UTImportedTypeDeclarations"][0]
    assert doc["LSItemContentTypes"] == [item["UTTypeIdentifier"]]
    assert item["UTTypeTagSpecification"]["public.filename-extension"] == ["ntest", "ntest2"]
    resources = target / "Resources"
    _resources(project, resources)
    assert (resources / "zh-CN.lproj/License.txt").read_bytes() == "许可".encode()
    assert "示例" in (resources / "zh-CN.lproj/InfoPlist.strings").read_text(encoding="utf-16")


def test_aur_recipe_has_verifiable_local_source_and_owned_files(project, tmp_path):
    import shutil

    bundle = tmp_path / "bundle"
    shutil.copytree(project.root, bundle / "app")
    (bundle / "runtime/bin").mkdir(parents=True)
    (bundle / "runtime/bin/python3").write_bytes(b"python")
    staging = tmp_path / "portable"
    _layout(project, bundle, staging)
    launcher, desktop = _portable(project, staging, project.package_id, "$APPDIR")
    assert 'app="$APPDIR/opt/unix-smoke"' in launcher.read_text(encoding="utf-8")
    assert 'exec "$runtime/bin/python3" -I -B "$app/launch.py" "$@"' in launcher.read_text()
    assert "Exec=unix-smoke --serpens-open desktop %U" in desktop.read_text(encoding="utf-8")
    destination = build_linux(project, bundle, tmp_path / "output", "aur")
    recipe = (destination / "PKGBUILD").read_text()
    source, = destination.glob("*.tar.gz")
    assert source.name in recipe and sha256(source.read_bytes()).hexdigest() in recipe
    with tarfile.open(source) as archive:
        names = archive.getnames()
        assert "usr/bin/unix-smoke" in names and "opt/unix-smoke/runtime/bin/python3" in names
        assert all(name.split("/")[0] in {"opt", "usr"} for name in names)
    with pytest.raises(FileExistsError):
        build_linux(project, bundle, tmp_path / "output", "aur")


@pytest.mark.parametrize("uri", [
    "file:test-notes://open/", "file:///tmp/test\n.ntest", "file://remote/path.ntest", "file:///bad%XY.ntest", "file:///tmp/test.ntest?x=3",
    "test-notes://other/", "https://open/", "--doctor", "test-notes://open/%00",
])
def test_untrusted_open_arguments_rejected(project, uri):
    with pytest.raises(ValueError):
        activation.desktop_events(project, [uri])


@pytest.mark.skipif(os.name != "posix", reason="POSIX desktop URI and flock")
def test_posix_forward_and_reopen(project, tmp_path):
    document = tmp_path / "中文 文档.ntest"
    document.touch()
    uri = "test-notes://open/?key=1"
    events = activation.desktop_events(project, [document.as_uri(), uri])
    assert events == [("file", "note", str(document)), ("url", "open", uri)]
    with Inbox(project.activation, tmp_path, project.identifier) as first:
        with Inbox(project.activation, tmp_path, project.identifier) as second:
            assert first.primary and not second.primary and second.enqueue(events)
            assert [row["value"] for row in first.pending()] == [str(document), uri]
    with Inbox(project.activation, tmp_path, project.identifier) as fresh:
        assert fresh.primary and not fresh.pending()


def test_acceptance_persists_by_content_and_denial_stops_launch(project, tmp_path, monkeypatch):
    args = NS(verify=False, doctor=False)
    home = tmp_path / "home"
    values = ["desktop", "test-notes://open/"]
    monkeypatch.setattr(activation.locale, "getlocale", lambda: ("zh_CN", "UTF-8"))
    prompts = []
    monkeypatch.setattr(activation, "_ask", lambda text, *_: prompts.append(text) or len(prompts) > 1)

    def run(bundle, config, args, inbox):
        assert activation.current.get() is inbox
        assert inbox.pending()[0]["route"] == "open"
        return 0

    assert activation.launch(None, project, args, values, run, home) == 13
    assert not home.exists()
    for _ in range(2):
        assert activation.launch(None, project, args, values, run, home) == 0
    assert activation.current.get() is None and prompts == ["许可", "许可"]
    (project.root / "许可.txt").write_bytes(b"revision")
    assert activation.launch(None, project, args, values, run, home) == 0
    assert prompts[-1] == "revision"


def test_modifier_locks_carbon_command_and_portal_change(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "plugins/global-shortcut/src"))
    from serpens_global_shortcut import parse
    from serpens_global_shortcut.linux import Portal, _lock_masks, _trigger
    from serpens_global_shortcut.macos import _ANSI

    assert parse("CmdOrCtrl+Shift+K", macos=True) == ("Shift+Command+K", 12, ord("K"))
    assert _ANSI[ord("K")] == 40
    assert _trigger(7, 119) == "CTRL+ALT+SHIFT+F8"
    assert _lock_masks([[1], [3], [], [], [4, 5]], {3, 4}) == {0, 2, 16, 18}
    events, lost = [], []
    backend = Portal(None, None)
    backend.active[1] = ("/session", "toggle", 1, 80, "Alt+P")
    backend.connect(lambda *args: events.append(args), lost.append)
    backend._signal(None, None, None, None, "ShortcutsChanged",
                    NS(unpack=lambda: ("/session", [("toggle", {"trigger_description": "Alt+J"})])))
    for signal in ("Activated", "Deactivated"):
        backend._signal(None, None, None, None, signal, NS(unpack=lambda: ("/session", "toggle", 1, {})))
    assert events == [(1, 1, 80, "Pressed", "Alt+J"), (1, 1, 80, "Released", "Alt+J")]
    backend._closed(None, None, "/session")
    assert lost == [1] and not backend.active


def test_late_portal_reply_after_document_close_releases_native_registration(monkeypatch):
    from weakref import WeakSet
    from serpens.runtime import CommandContext

    monkeypatch.syspath_prepend(str(ROOT / "plugins/global-shortcut/src"))
    from serpens_global_shortcut import Plugin, Shortcuts

    class Document:
        def run_on_ui(self, callback):
            done = Future()
            done.set_result(callback())
            return done

        def on_close(self, callback):
            self.close = callback
            return self.run_on_ui(lambda: None)

    window = Document()
    active = set()

    def register(token, mods, key):
        window.close()  # A navigation is processed by the portal's nested GLib loop.
        active.add(token)

    plugin = Plugin()
    plugin._lock, plugin._tracked, plugin._revoked = asyncio.Lock(), WeakSet(), WeakSet()
    plugin.service = Shortcuts({"a": "Ctrl+A"}, NS(register=register, unregister=active.remove))
    outcome = asyncio.run(plugin.register(actions=["a"], context=CommandContext(window=window)))
    assert outcome == {"ok": False, "code": "DENIED"} and not active
    assert not plugin.service.is_registered("a", owner=window)


def test_store_entitlements_must_match_identity_and_be_sandboxed(project, tmp_path, monkeypatch):
    from serpens.distribution import macos
    profile = tmp_path / "provisioning"
    profile.write_bytes(b"fixture")
    entitlements = tmp_path / "entitlements"
    destination = tmp_path / "Contents"
    destination.mkdir()
    monkeypatch.setenv("SERPENS_MAC_STORE_PROFILE", str(profile))
    monkeypatch.setenv("SERPENS_MAC_STORE_ENTITLEMENTS", str(entitlements))
    identifier = "TEAM." + project.identifier
    app_id = "com.apple.application-identifier"
    sandbox = "com.apple.security.app-sandbox"
    decoded = plistlib.dumps({"TeamIdentifier": ["TEAM"], "Entitlements": {app_id: identifier}})
    monkeypatch.setattr(macos.subprocess, "check_output", lambda *args, **kwargs: decoded)
    for bad in ({app_id: "other", sandbox: True}, {app_id: identifier, sandbox: False},
                {app_id: identifier, sandbox: True, "get-task-allow": True}):
        entitlements.write_bytes(plistlib.dumps(bad))
        with pytest.raises(ValueError):
            macos._store_files(project, destination, tmp_path)
        assert not any(destination.iterdir())
    entitlements.write_bytes(plistlib.dumps({app_id: identifier, sandbox: True}))
    main, child = macos._store_files(project, destination, tmp_path)
    assert main == entitlements
    assert plistlib.loads(child.read_bytes()) == {sandbox: True, "com.apple.security.inherit": True}
    assert (destination / "embedded.provisionprofile").read_bytes() == profile.read_bytes()


def test_packaged_notification_identity_matches_project_and_plugin(project, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "plugins/notifications/src"))
    import serpens_notifications as notices
    monkeypatch.setattr(notices, "sys", NS(platform="linux"))
    destination = project.root.parent / "manifest.json"
    assert not notices._installed(project)
    manifest = {"installation": project.installation("deb"), "plugins": ["notifications"],
                "package_id": project.package_id, "platform": "linux"}
    destination.write_text(json.dumps(manifest))
    assert notices._installed(project)
    for changed in ({"installation": {"identifier": "other"}}, {"plugins": []},
                    {"platform": "macos"}, {"package_id": "other"}):
        destination.write_text(json.dumps({**manifest, **changed}))
        assert not notices._installed(project)


def test_notifications_ignore_old_daemon_and_report_unavailable_actions(monkeypatch, project, tmp_path):
    monkeypatch.syspath_prepend(str(ROOT / "plugins/notifications/src"))
    from serpens_notifications import Notifications
    from serpens_notifications.linux import Freedesktop

    backend = Freedesktop.__new__(Freedesktop)
    backend.owner = ":1.2"
    backend.lock = RLock()
    closed, actions = [], []
    backend.live = {"abc": (21, "open", closed.append)}
    backend.activate = actions.append
    event = NS(unpack=lambda: (21, "default"))
    backend._signal(None, ":1.1", "ActionInvoked", event)
    assert not actions
    backend._signal(None, ":1.2", "ActionInvoked", event)
    assert actions == ["open"]
    backend.capabilities = {"actions"}
    backend.proxy = NS(get_name_owner=lambda: None)
    backend._owner_changed()
    assert closed == ["server_restarted"] and not backend.live and not backend.supports_actions
    assert backend.status() == "unsupported"
    backend._call = lambda method: (["body"],)
    settings = NS(categories={"events": {"actions": ["open"]}})
    app = Notifications(settings, tmp_path / "test.sqlite", backend)
    assert app.send_notification("events", "id", "hello", action="open")["code"] == "ACTIONS_UNAVAILABLE"
