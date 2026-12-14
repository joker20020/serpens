import os
from pathlib import Path
import shutil
import subprocess

import pytest

from serpens.build_deb import build_deb
from serpens.config import BuildSettings


@pytest.fixture
def bundle(tmp_path):
    root = tmp_path / "bundle"
    interpreter = root / "runtime" / "bin" / "python3"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_bytes(b"bundled python")
    interpreter.chmod(0o755)
    (root / "app").mkdir()
    (root / "app" / "index.html").write_bytes(b"<h1>Notes</h1>")
    (root / "launch.py").write_bytes(b"print('Notes')\n")
    (root / "manifest.json").write_bytes(b'{"mode": "brownfield"}\n')
    return root


@pytest.mark.parametrize("branded", [False, True])
def test_deb_installs_app_and_private_runtime(bundle, tmp_path, monkeypatch, branded):
    extracted = tmp_path / "extracted"
    dpkg_deb = shutil.which("dpkg-deb")
    if dpkg_deb is None:
        # Exercise the package layout on development hosts without dpkg.
        def build_archive(args, **kwargs):
            assert args[:3] == ["dpkg-deb", "--root-owner-group", "--build"]
            shutil.copytree(args[-2], extracted, symlinks=True)
            Path(args[-1]).write_bytes(b"archive")
            return subprocess.CompletedProcess(args, 0, "", "")

        monkeypatch.setattr("serpens.build_deb.subprocess.run", build_archive)

    output = tmp_path / "artifacts" / "notes.deb"
    options = {}
    if branded:
        icon = Path("assets/应用 图标.png")
        (bundle / "app" / icon.parent).mkdir()
        (bundle / "app" / icon).write_bytes(b"bundled icon")
        options = {"title": " 档案\\索引 ", "icon": icon}
    options["settings"] = BuildSettings(maintainer="Example Team", description="Example app", category="Office")
    assert build_deb(bundle, output, package_id="serpens-notes", version="0.1.0", **options) == output
    assert output.is_file()
    if dpkg_deb:
        subprocess.run([dpkg_deb, "--raw-extract", output, extracted], check=True)

    control = (extracted / "DEBIAN" / "control").read_text(encoding="utf-8")
    assert "Package: serpens-notes\n" in control
    assert "Version: 0.1.0\n" in control
    assert "Architecture: amd64\n" in control
    assert "Maintainer: Example Team\n" in control
    assert "Description: Example app\n" in control
    depends = next(line for line in control.splitlines() if line.startswith("Depends: "))
    assert {"gir1.2-gtk-4.0", "gir1.2-webkit-6.0", "python3-gi"} <= set(depends[9:].split(", "))
    assert list((extracted / "DEBIAN").iterdir()) == [extracted / "DEBIAN" / "control"]

    installed = extracted / "opt" / "serpens-notes"
    assert (installed / "runtime" / "bin" / "python3").read_bytes() == b"bundled python"
    assert (installed / "app" / "index.html").read_bytes() == b"<h1>Notes</h1>"
    assert (installed / "launch.py").read_bytes() == (bundle / "launch.py").read_bytes()
    assert (installed / "manifest.json").read_bytes() == (bundle / "manifest.json").read_bytes()
    desktop = extracted / "usr" / "share" / "applications" / "serpens-notes.desktop"
    desktop_entries = desktop.read_text(encoding="utf-8").splitlines()
    assert "Exec=/usr/bin/serpens-notes" in desktop_entries
    assert "Categories=Office;" in desktop_entries
    if branded:
        assert r"Name=\s档案\\索引\s" in desktop_entries
        assert "Icon=/opt/serpens-notes/app/assets/应用 图标.png" in desktop_entries
        assert (installed / "app" / icon).read_bytes() == b"bundled icon"
    else:
        assert "Name=Serpens Notes" in desktop_entries
        assert not any(line.startswith("Icon=") for line in desktop_entries)
    launcher = extracted / "usr" / "bin" / "serpens-notes"
    assert launcher.read_bytes().startswith(b"#!/bin/sh\n")
    assert b'"$runtime/bin/python3" -I -B "$app/launch.py" "$@"' in launcher.read_bytes()
    if os.name == "posix":
        assert launcher.stat().st_mode & 0o111 == 0o111
        assert (installed / "runtime" / "bin" / "python3").stat().st_mode & 0o111 == 0o111


@pytest.mark.parametrize("package_id,version", [("../notes", "0.1.0"), ("notes", "0.1\nDepends: python3")])
def test_deb_rejects_invalid_metadata(bundle, tmp_path, package_id, version):
    output = tmp_path / "notes.deb"
    with pytest.raises(ValueError):
        build_deb(bundle, output, package_id=package_id, version=version)
    assert not output.exists()


@pytest.mark.parametrize("icon", [Path("../outside.png"), Path("missing.png"), Path("index.html")])
def test_deb_rejects_icon_paths_without_a_packaged_png(bundle, tmp_path, icon):
    (bundle / "outside.png").write_bytes(b"not under app")
    output = tmp_path / "notes.deb"
    with pytest.raises(ValueError, match="icon"):
        build_deb(bundle, output, package_id="serpens-notes", version="0.1.0", icon=icon)
    assert not output.exists()


def test_failed_deb_build_preserves_existing_package(bundle, tmp_path, monkeypatch):
    output = tmp_path / "notes.deb"
    output.write_bytes(b"previous archive")

    def fail_archive(args, **kwargs):
        Path(args[-1]).write_bytes(b"incomplete archive")
        return subprocess.CompletedProcess(args, 2, "", "compression failed")

    monkeypatch.setattr("serpens.build_deb.subprocess.run", fail_archive)
    with pytest.raises(OSError, match="compression failed"):
        build_deb(bundle, output, package_id="serpens-notes", version="0.1.0")
    assert output.read_bytes() == b"previous archive"
    assert list(tmp_path.glob(".serpens-deb-*")) == []


@pytest.mark.skipif(os.name != "posix", reason="Packaging preserves POSIX symbolic links")
def test_deb_rejects_links_outside_application(bundle, tmp_path):
    (bundle / "app" / "other").symlink_to("../../other")
    output = tmp_path / "notes.deb"
    with pytest.raises(ValueError, match="link escapes"):
        build_deb(bundle, output, package_id="serpens-notes", version="0.1.0")
    assert not output.exists()
