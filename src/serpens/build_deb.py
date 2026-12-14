"""Build a Debian package from a staged Serpens application bundle."""

from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from serpens.config import BuildSettings


_PACKAGE_ID = re.compile(r"[a-z0-9][a-z0-9+.-]+")
_VERSION = re.compile(r"[0-9][a-zA-Z0-9.+:~-]*")


def build_deb(
    bundle: Path, output: Path, *, package_id: str, version: str,
    title: str | None = None, icon: Path | None = None, settings: BuildSettings = BuildSettings(),
) -> Path:
    """Package an Ubuntu amd64 bundle, with an optional icon relative to bundle/app."""
    if not _PACKAGE_ID.fullmatch(package_id):
        raise ValueError(f"Invalid Debian package name: {package_id!r}")
    if not _VERSION.fullmatch(version):
        raise ValueError(f"Invalid Debian package version: {version!r}")
    if not (bundle / "app").is_dir() or not all(
        (bundle / path).is_file() for path in ("runtime/bin/python3", "launch.py", "manifest.json")
    ):
        raise ValueError("The bundle must contain app/, runtime/bin/python3, launch.py, and manifest.json")
    if icon is not None:
        app = (bundle / "app").resolve()
        path = (app / icon).resolve()
        if icon.is_absolute() or not path.is_relative_to(app) or path.suffix.lower() != ".png" or not path.is_file():
            raise ValueError("The desktop icon must be a PNG path relative to bundle/app")
        icon = path.relative_to(app)
    if output.suffix != ".deb":
        output = output / f"{package_id}_{version.split(':', 1)[-1]}_amd64.deb"

    with TemporaryDirectory(prefix="serpens-deb-") as work_dir:
        package = Path(work_dir).resolve() / "package"
        installed = package / "opt" / package_id
        shutil.copytree(bundle, installed, symlinks=True)
        _write_metadata(package, package_id, version, title, icon, settings)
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


def _desktop_value(value: str) -> str:
    escaped = value.replace("\\", r"\\").replace("\t", r"\t").replace("\r", r"\r").replace("\n", r"\n")
    return re.sub(r"^ +| +$", lambda spaces: r"\s" * len(spaces[0]), escaped)


def _write_metadata(package: Path, package_id: str, version: str, title: str | None, icon: Path | None,
                    settings: BuildSettings) -> None:
    description = settings.description or f"{package_id} desktop application"
    control = package / "DEBIAN" / "control"
    control.parent.mkdir()
    control.write_text(
        f"Package: {package_id}\n"
        f"Version: {version}\n"
        "Architecture: amd64\n"
        f"Maintainer: {settings.maintainer}\n"
        "Section: utils\n"
        "Priority: optional\n"
        "Depends: gir1.2-gtk-4.0, gir1.2-webkit-6.0, python3-gi\n"
        f"Description: {description}\n",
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
    name = _desktop_value(title or package_id.replace("-", " ").title())
    icon_entry = ""
    if icon is not None:
        installed_icon = _desktop_value(f"/opt/{package_id}/app/{icon.as_posix()}")
        icon_entry = f"Icon={installed_icon}\n"
    desktop.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={name}\n"
        f"{icon_entry}"
        f"Exec=/usr/bin/{package_id}\n"
        "Terminal=false\n"
        f"Categories={settings.category};\n",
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
