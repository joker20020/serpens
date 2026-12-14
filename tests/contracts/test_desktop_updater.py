"""Update ownership, signed target selection and safe macOS staging."""

import json
import platform
import plistlib
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest


@pytest.fixture
def updater(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2] / "plugins/updater/src"))
    from serpens_updater import macos_install, manifest, plugin

    return SimpleNamespace(mac=macos_install, manifest=manifest, plugin=plugin)


@pytest.mark.parametrize("system,kind", [
    ("windows", "msi"), ("windows", "msix"), ("macos", "pkg"), ("linux", "appimage"),
    ("linux", "snap"), ("linux", "flatpak"), ("linux", "rpm"), ("linux", "aur")])
def test_managed_install_disables_self_update(updater, tmp_path, system, kind):
    config = SimpleNamespace(root=tmp_path / "app")
    (tmp_path / "manifest.json").write_text(json.dumps({"installation": {"format": kind}}))
    assert updater.plugin._managed(config, system)


def test_macos_staging_validates_identity_and_recovers(updater, tmp_path):
    mac = updater.mac
    metadata = dict(CFBundleIdentifier="org.test", CFBundleExecutable="notes", CFBundleShortVersionString="2.0.0")
    manifest = dict(package_id="notes", version="2.0.0", mode="isolation", platform="macos",
                    arch=platform.machine(), installation={"format": "app"})
    config = SimpleNamespace(identifier="org.test", package_id="notes", mode="isolation")
    archive = tmp_path / "notes.app.zip"
    with ZipFile(archive, "w") as zip_file:
        zip_file.writestr("Notes.app/Contents/Info.plist", plistlib.dumps(metadata))
        zip_file.writestr("Notes.app/Contents/Resources/serpens/manifest.json", json.dumps(manifest))
    app = mac.extract_app(archive, tmp_path / "staged")
    mac.verify_metadata(app, config, "2.0.0")
    with pytest.raises(OSError):
        mac.verify_metadata(app, config, "2.0.1")
    with pytest.raises(OSError):
        mac.replace_app(app, tmp_path / "missing")
    assert app.is_dir()
    with ZipFile(archive, "w") as zip_file:
        zip_file.writestr("Notes.app/../../other", "x")
    with pytest.raises(OSError):
        mac.extract_app(archive, tmp_path / "unsafe")
    assert not (tmp_path / "other").exists()
    for arch in ("arm64", "x86_64"):
        assert f"macos-{arch}-isolation" in updater.manifest.TARGETS
