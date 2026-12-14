"""Build native Linux packages using the platform's packaging utilities."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory

from serpens._files import publish_directory
from serpens.build_deb import _notification_service, _set_permissions, _write_metadata


def _run(*argv, cwd):
    subprocess.run(list(map(str, argv)), cwd=cwd, timeout=900, check=True)


def _layout(config, bundle, package):
    app = package / "opt" / config.package_id
    shutil.copytree(bundle, app, symlinks=True)
    icon = config.linux_icon.relative_to(config.root) if config.linux_icon else None
    _write_metadata(package, config.package_id, config.version, config.title, icon, config.build)
    # The staging tree is private and newly created. Package-manager metadata is added separately.
    (package / "DEBIAN/control").unlink()
    (package / "DEBIAN").rmdir()
    _set_permissions(package, app)
    return app


def _portable(config, package, name, prefix, icon_id=None):
    package_id = config.package_id
    launcher = package / "usr/bin" / package_id
    desktop = package / "usr/share/applications" / f"{package_id}.desktop"
    launcher.write_text(launcher.read_text(encoding="utf-8").replace(
        'app="/opt/', 'app="' + prefix + '/opt/'), encoding="utf-8", newline="\n")
    desktop_body = desktop.read_text(encoding="utf-8").replace(f"Exec=/usr/bin/{package_id}", f"Exec={name}")
    if not config.linux_icon:
        raise ValueError("This format requires app.icon.linux")
    icon = icon_id or package_id
    desktop_body = re.sub(r"(?m)^Icon=.*$", f"Icon={icon}", desktop_body)
    desktop.write_text(desktop_body, encoding="utf-8", newline="\n")
    return launcher, desktop


def _appimage(config, package, destination):
    launcher, desktop = _portable(config, package, config.package_id, "$APPDIR")
    shutil.copy2(launcher, package / "AppRun")
    shutil.copy2(desktop, package / desktop.name)
    shutil.copy2(config.linux_icon, package / f"{config.package_id}.png")
    shutil.copy2(config.linux_icon, package / ".DirIcon")
    _run("appimagetool", package, destination, cwd=package.parent)


def _rpm(config, package, destination):
    # rpmbuild only receives validated slugs and versions. The staged tree is copied verbatim.
    work = package.parent
    for name in ("BUILD", "BUILDROOT", "RPMS", "SOURCES", "SPECS", "SRPMS"):
        (work / name).mkdir()
    spec = work / "SPECS/app.spec"
    name = config.package_id
    spec.write_text(f"""Name: {name}
Version: {config.version}
Release: 1
Summary: {name} desktop application
License: LicenseRef-{name}
Requires: gtk4, webkitgtk6.0, python3-gobject, shared-mime-info, desktop-file-utils
%global __os_install_post %{{nil}}
%description
{name}
%install
mkdir -p "%{{buildroot}}"
cp -a "%{{_topdir}}/stage/." "%{{buildroot}}/"
%files
/opt/{name}
/usr/bin/{name}
/usr/share/applications/{name}.desktop
""" + (f"/usr/share/mime/packages/{name}.xml\n" if config.build.file_associations else "") +
                    (f"/usr/share/doc/{name}\n" if config.build.license else ""), encoding="utf-8")
    _run("rpmbuild", "--define", f"_topdir {work}", "-bb", spec, cwd=work)
    result, = (work / "RPMS").rglob("*.rpm")
    result.replace(destination)


def _aur(config, package, destination):
    destination.mkdir()
    name, version = config.package_id, config.version
    filename = f"{name}-{version}-x86_64.tar.gz"
    archive = destination / filename
    with tarfile.open(archive, "w:gz") as out:
        for folder in ("opt", "usr"):
            out.add(package / folder, arcname=folder)
    with archive.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    (destination / "PKGBUILD").write_text(f"""pkgname={name}
pkgver={version}
pkgrel=1
pkgdesc='{name} desktop application'
arch=('x86_64')
license=('LicenseRef-{name}')
depends=('python-gobject' 'gtk4' 'webkitgtk-6.0' 'shared-mime-info' 'desktop-file-utils')
source=('{filename}')
sha256sums=('{digest}')

package() {{
    cp -a "$srcdir/opt" "$srcdir/usr" "$pkgdir/"
}}
""", encoding="utf-8", newline="\n")


def _snap(config, package, destination):
    name = config.package_id
    if len(name) > 40 or "--" in name or name.endswith("-"):
        raise ValueError("Invalid Snap package name")
    _, desktop = _portable(config, package, name, "$SNAP")
    gui = package / "meta/gui"
    gui.mkdir(parents=True)
    shutil.copy2(config.linux_icon, gui / "icon.png")
    (gui / desktop.name).write_text(desktop.read_text(encoding="utf-8").replace(
        f"Icon={name}\n", "Icon=${SNAP}/meta/gui/icon.png\n"), encoding="utf-8", newline="\n")
    # The classic package uses the host's GTK and WebKitGTK. It is not a strict sandbox.
    (package / "meta/snap.yaml").write_text(json.dumps({
        "name": name, "version": config.version, "base": "core24", "confinement": "classic",
        "summary": config.title or name, "description": config.build.description or name,
        "architectures": ["amd64"], "apps": {name: {"command": f"usr/bin/{name}"}},
    }), encoding="utf-8")
    _run("snap", "pack", package, destination.parent, f"--filename={destination.name}", cwd=package.parent)


def _flatpak(config, package, destination):
    name, identity = config.package_id, config.identifier
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*){2,}", identity):
        raise ValueError("Flatpak needs a reverse-DNS app.identifier with at least three components")
    branch = os.environ.get("SERPENS_FLATPAK_BRANCH")
    if not branch or not re.fullmatch(r"[0-9]+", branch):
        raise ValueError("Select the installed GNOME runtime with SERPENS_FLATPAK_BRANCH")
    work = package.parent
    _, desktop = _portable(config, package, name, "/app", identity)
    desktop.rename(desktop.with_name(identity + ".desktop"))
    _notification_service(package, package / "opt" / name, name, flatpak=True)
    icon_dir = package / "usr/share/icons/hicolor/256x256/apps"
    icon_dir.mkdir(parents=True)
    shutil.copy2(config.linux_icon, icon_dir / f"{identity}.png")
    app = work / "app"
    repo = work / "repo"
    _run("flatpak", "build-init", app, identity, "org.gnome.Sdk", "org.gnome.Platform", branch, cwd=work)
    # Check the runtime ABI before exporting. A missing in-sandbox dependency is a build failure.
    shutil.copytree(package / "usr", app / "files", dirs_exist_ok=True)
    shutil.copytree(package / "opt", app / "files/opt")
    _run("flatpak", "build", app, f"/app/bin/{name}", "--doctor", cwd=work)
    _run("flatpak", "build-finish", f"--command={name}", "--socket=wayland", "--socket=fallback-x11",
         "--share=ipc", "--device=dri", app, cwd=work)
    _run("flatpak", "build-export", repo, app, cwd=work)
    _run("flatpak", "build-bundle", repo, destination, identity, cwd=work)


def build_linux(config, bundle, output, format):
    builders = {"appimage": _appimage, "rpm": _rpm, "flatpak": _flatpak, "snap": _snap, "aur": _aur}
    if format not in builders:
        raise ValueError("Unsupported Linux package format")
    suffix = {"appimage": "AppImage", "aur": "aur"}.get(format, format)
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    target = output / f"{config.package_id}-{config.version}-{config.mode}.{suffix}"
    with TemporaryDirectory(dir=output, prefix=".linux-") as work:
        package = Path(work) / "stage"
        _layout(config, bundle, package)
        built = Path(work) / target.name
        builders[format](config, package, built)
        if format == "aur":
            publish_directory(built, target)
        else:
            if not built.is_file() or not built.stat().st_size:
                raise ValueError(f"No {format} artifact was generated")
            built.replace(target)
    return target
