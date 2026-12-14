import hashlib
from pathlib import Path
from xml.etree import ElementTree

import pytest
from PIL import Image

from serpens.activation import _lock
from serpens.config import ProjectConfig
from serpens.distribution.cleanup import clean_data
from serpens.distribution.windows import _msix, _wix
from serpens.notification_identity import scheme
from serpens.tooling.build import hook, make_icons, validate_payload


@pytest.fixture
def project(tmp_path):
    (tmp_path / "serpens.toml").write_text("""
[app]
id = "app-test"
version = "1.2.3"
[build]
resources = ["a.txt"]
before_build = ["{python}", "-c", "raise SystemExit(4)"]
""")
    return ProjectConfig.load(tmp_path)


def test_cleanup_is_scoped_and_defers_live_instances(tmp_path, project):
    base = tmp_path / project.package_id
    prefix = hashlib.sha256(project.identifier.encode()).hexdigest()[:32]
    lock = base / "activation" / (prefix + "-2.lock")
    owned = [lock.with_suffix(".sqlite-wal"), base / "notifications" / (scheme(project.identifier) + ".sqlite"),
             base / "desktop/EBWebView/Default/Cache/f"]
    keep = [base / "activation/another-app.sqlite", base / "desktop/EBWebView/Default/Cookies",
            base / "settings.json", tmp_path / "neighbor/desktop/EBWebView/Default/Cache/keep"]
    for file in [lock, *owned, *keep]:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"test")
    with lock.open("r+b") as active:
        _lock(active, True)
        assert clean_data(project, tmp_path) == []
        assert all(file.exists() for file in owned)
    clean_data(project, tmp_path)
    assert not any(file.exists() for file in [lock, *owned])
    assert all(file.read_bytes() == b"test" for file in keep)
    assert clean_data(project, tmp_path) == []


def test_icons_hooks_and_staging(tmp_path, project):
    with pytest.raises(ValueError, match="before_build"):
        hook(project, "before_build", "bundle", tmp_path)
    with pytest.raises(ValueError, match="Invalid resource"):
        validate_payload(project)
    (tmp_path / "a.txt").write_bytes(b"a")
    with pytest.raises(ValueError, match="missing"):
        validate_payload(project, tmp_path / "missing")
    validate_payload(project, tmp_path)
    source = tmp_path / "logo.png"
    Image.new("RGBA", (20, 40), "blue").save(source)
    out = make_icons(source, tmp_path / "icons")
    assert len(list(out.glob("*.png"))) == 11
    for name in ("icon.ico", "icon.icns", "150x150.png"):
        with Image.open(out / name) as result:
            assert result.width == result.height


def test_package_identity_and_uninstall_condition(project, monkeypatch):
    monkeypatch.delenv("SERPENS_MSIX_PUBLISHER", raising=False)
    with pytest.raises(ValueError, match="PUBLISHER"):
        _msix(project)
    monkeypatch.setenv("SERPENS_MSIX_PUBLISHER", "CN=Test")
    manifest = ElementTree.fromstring(ElementTree.tostring(_msix(project)))
    assert manifest.find("{*}Identity").attrib["Version"] == "1.2.3.0"
    wix = _wix(project, Path("payload"))
    assert "UPGRADINGPRODUCTCODE" in wix.find(".//Custom").attrib["Condition"]
