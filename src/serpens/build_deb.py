"""Build a Debian package from a staged Serpens application bundle."""

from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory


_PACKAGE_ID = re.compile(r"[a-z0-9][a-z0-9+.-]+")
_VERSION = re.compile(r"[0-9][a-zA-Z0-9.+:~-]*")


def build_deb(bundle: Path, output: Path, *, package_id: str, version: str) -> Path:
    """Package an Ubuntu amd64 bundle at a .deb path or in an output directory."""
    if not _PACKAGE_ID.fullmatch(package_id):
        raise ValueError(f"Invalid Debian package name: {package_id!r}")
    if not _VERSION.fullmatch(version):
        raise ValueError(f"Invalid Debian package version: {version!r}")
    if not (bundle / "app").is_dir() or not all(
        (bundle / path).is_file() for path in ("runtime/bin/python3", "launch.py", "manifest.json")
    ):
        raise ValueError("The bundle must contain app/, runtime/bin/python3, launch.py, and manifest.json")
    if output.suffix != ".deb":
        output = output / f"{package_id}_{version.split(':', 1)[-1]}_amd64.deb"

    with TemporaryDirectory(prefix="serpens-deb-") as work_dir:
        package = Path(work_dir).resolve() / "package"
        installed = package / "opt" / package_id
        shutil.copytree(bundle, installed, symlinks=True)
        _write_metadata(package, package_id, version)
        _set_permissions(package, installed)
        (installed / "runtime" / "bin" / "python3").chmod(0o755)

        output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".serpens-deb-", dir=output.parent) as output_dir:
            archive = Path(output_dir) / output.name
            try:
                result = subprocess.run(
                    ["dpkg-deb", "--root-owner-group", "--build", str(package), str(archive.resolve())],
                    capture_output=True, text=True,
                )
            except FileNotFoundError as error:
                raise OSError("Building a .deb requires dpkg-deb") from error
            if result.returncode:
                raise OSError(f"dpkg-deb could not build {output.name}: {result.stderr.strip()}")
            archive.replace(output)
    return output


def _write_metadata(package: Path, package_id: str, version: str) -> None:
    control = package / "DEBIAN" / "control"
    control.parent.mkdir()
    control.write_text(
        f"Package: {package_id}\n"
        f"Version: {version}\n"
        "Architecture: amd64\n"
        "Maintainer: Serpens\n"
        "Section: utils\n"
        "Priority: optional\n"
        "Depends: gir1.2-gtk-4.0, gir1.2-webkit-6.0, python3-gi\n"
        f"Description: {package_id} desktop application\n",
        encoding="utf-8", newline="\n",
    )

    launcher = package / "usr" / "bin" / package_id
    launcher.parent.mkdir(parents=True)
    launcher.write_text(
        "#!/bin/sh\n"
        f'app="/opt/{package_id}"\n'
        'runtime="$app/runtime"\n'
        'export LD_LIBRARY_PATH="$runtime/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"\n'
        'exec "$runtime/bin/python3" -I -B "$app/launch.py" "$@"\n',
        encoding="utf-8", newline="\n",
    )
    launcher.chmod(0o755)

    desktop = package / "usr" / "share" / "applications" / f"{package_id}.desktop"
    desktop.parent.mkdir(parents=True)
    desktop.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={package_id.replace('-', ' ').title()}\n"
        f"Exec=/usr/bin/{package_id}\n"
        "Terminal=false\n"
        "Categories=Utility;\n",
        encoding="utf-8", newline="\n",
    )


def _set_permissions(package: Path, installed: Path) -> None:
    package.chmod(0o755)
    for path in package.rglob("*"):
        if path.is_symlink():
            if path.readlink().is_absolute() or not path.resolve().is_relative_to(installed):
                raise ValueError(f"Bundle link escapes the installed application: {path.relative_to(package)}")
        elif path.is_dir() or path.stat().st_mode & 0o111:
            path.chmod(0o755)
        else:
            path.chmod(0o644)
