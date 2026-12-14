"""Assemble a relocatable application from the selected CPython environment."""

import ast
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import platform
import re
import shutil
import sys
import sysconfig
import tempfile

from serpens._files import publish_directory


_local = {".git", ".venv", ".serpens", ".artifacts", ".pytest_cache", "__pycache__", "node_modules", ".env", ".npmrc", ".pypirc", "release.local.toml"}
_serpens_pth = {"_editable_impl_serpens.pth", "_editable_impl_serpens_desktop.pth"}
_launcher = """from pathlib import Path
import site
import sys

ROOT = Path(__file__).resolve().parent
if sys.platform == "linux":
    site.addsitedir(str(ROOT / "runtime" / "lib" / "python3.12" / "site-packages"))
    # Ubuntu supplies the ABI-matched GI bindings and desktop libraries.
    for directory in ("/usr/lib/python3/dist-packages", "/usr/lib/python3.12/site-packages",
                      "/usr/lib64/python3.12/site-packages"):
        if (Path(directory) / "gi").is_dir() and directory not in sys.path:
            sys.path.append(directory)

from serpens.__main__ import installed_main
raise SystemExit(installed_main(ROOT))
"""


def _copy(source, target, *, exclude=(), omit=None, check_links=True):
    def ignore(directory, names):
        ignored = set()
        for name in names:
            path = Path(directory) / name
            if (name in exclude or path == omit or name.endswith((".pyc", ".pyo"))
                    or exclude is _local and (name.startswith(".env.") or name.lower().endswith(
                        (".pfx", ".p12", ".key", ".p8", ".pem", ".mobileprovision", ".provisionprofile", ".local.env")
                    ))):
                ignored.add(name)
            elif check_links and path.is_symlink():
                raise ValueError(f"Cannot bundle symbolic link {path}. Include its contents explicitly.")
        return ignored
    shutil.copytree(source, target, ignore=ignore)


def copy_project(source, target, *, omit=None):
    _copy(source, target, exclude=_local, omit=omit)


def check_site(site):
    for pth in sorted(site.glob("*.pth")):
        if pth.name in _serpens_pth:
            continue
        for line in pth.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith(("import ", "import\t")):
                # Keep wheel startup hooks and identify literal absolute path references.
                tree = ast.parse(line)
                if not any(
                    isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and os.path.isabs(node.value) for node in ast.walk(tree)
                ):
                    continue
            else:
                entry = site / line
                if entry.resolve().is_relative_to(site.resolve()) and not os.path.isabs(line):
                    continue
            raise ValueError(f"{pth.name} references an uncollected external location: {line}")
    for dist in sorted(site.glob("*.dist-info")):
        marker = dist / "direct_url.json"
        if marker.is_file() and json.loads(marker.read_text(encoding="utf-8")).get("dir_info", {}).get("editable"):
            if dist.name.lower().split("-", 1)[0] not in {"serpens", "serpens_desktop"}:
                raise ValueError(f"Editable dependency {dist.name}: install a wheel in the selected environment")


def _digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_manifest(root, data):
    files = {file.relative_to(root).as_posix(): _digest(file)
             for file in sorted(root.rglob("*")) if file.is_file() and file != root / "manifest.json"}
    (root / "manifest.json").write_text(
        json.dumps({**data, "files": files}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def _runtime(destination, site, system):
    destination.mkdir()
    stdlib = Path(sysconfig.get_path("stdlib"))
    if system == "windows":
        base = Path(sys._base_executable).resolve(strict=True).parent
        for name in ("python.exe", "pythonw.exe", "LICENSE.txt"):
            path = base / name
            if path.is_file():
                shutil.copy2(path, destination)
        if not (destination / "python.exe").is_file() or not (destination / "pythonw.exe").is_file():
            raise ValueError("The base CPython is missing python.exe or pythonw.exe")
        for dll in base.glob("*.dll"):
            shutil.copy2(dll, destination)
        for name in ("DLLs", "tcl"):
            if (base / name).is_dir():
                _copy(base / name, destination / name)
        library = destination / "Lib"
    else:
        if sys.version_info[:2] != (3, 12):
            raise ValueError("Ubuntu 24.04 bundles require the project's Ubuntu Python 3.12 environment")
        (destination / "bin").mkdir()
        shutil.copy2(Path(sys._base_executable).resolve(strict=True), destination / "bin" / "python3")
        (destination / "lib").mkdir()
        filename = sysconfig.get_config_var("INSTSONAME")
        if filename:
            shared = Path(sysconfig.get_config_var("LIBDIR")) / filename
            if shared.is_file():
                shutil.copy2(shared, destination / "lib" / filename)
        library = destination / "lib" / "python3.12"
    _copy(stdlib, library, exclude={"site-packages", "dist-packages", "__pycache__"}, check_links=False)
    target_site = library / "site-packages"
    _copy(site, target_site, exclude=_serpens_pth | {"__pycache__"})
    if any((site / filename).is_file() for filename in _serpens_pth):
        _copy(Path(__file__).parent, target_site / "serpens", exclude={"__pycache__"})
    for marker in target_site.glob("*.dist-info/direct_url.json"):
        marker.unlink()  # Install origins may contain build-machine paths.
    if system == "linux":
        (target_site / "serpens_ubuntu_gi.pth").write_text(
            "/usr/lib/python3/dist-packages\n", encoding="utf-8"
        )
    return destination / ("python.exe" if system == "windows" else "bin/python3")


def stage(config, plan, bundle, *, loader=None, omit=None, format="bundle"):
    system = "windows" if sys.platform == "win32" else "linux"
    if platform.machine().lower() not in ("amd64", "x86_64"):
        raise ValueError("Serpens first release targets x86-64")
    site = Path(sysconfig.get_path("purelib")).resolve()
    if not site.is_relative_to(Path(sys.prefix).resolve()) or sys.prefix == sys.base_prefix:
        raise ValueError("Start the build from the project's uv virtual environment")
    check_site(site)
    bundle.mkdir()
    _runtime(bundle / "runtime", site, system)
    copy_project(config.root, bundle / "app", omit=omit)
    from serpens.tooling.build import validate_payload
    validate_payload(config, bundle / "app")
    if system == "windows":
        (bundle / "tools").mkdir()
        shutil.copy2(loader, bundle / "tools" / "WebView2Loader.dll")
    (bundle / "launch.py").write_text(_launcher, encoding="utf-8")
    from serpens.ipc.authority import Peer

    write_manifest(bundle, {
        "package_id": config.package_id, "version": config.version, "platform": system, "arch": "x86_64",
        "installation": config.installation(format),
        "mode": config.mode, "python": platform.python_version(),
        "system_dependencies": ["WebView2 Evergreen Runtime"] if system == "windows" else [
            "python3-gi", "gir1.2-gtk-4.0", "gir1.2-webkit-6.0",
        ],
        "distributions": sorted(
            ({"name": d.metadata["Name"], "version": d.version} for d in metadata.distributions(path=[str(site)])),
            key=lambda item: item["name"].lower(),
        ),
        "plugins": [entry.id for entry in plan.entries],
        "capabilities": {label: plan.authority.describe(Peer(label, system, "app")) for label in config.windows},
    })


def build(config, plan, output, format, loader):
    from serpens.tooling.build import hook, validate_payload
    hook(config, "before_build", format, output.resolve())
    validate_payload(config)
    artifact = _build(config, plan, output, format, loader)
    if sys.platform == "win32" and format in ("installer", "msi", "msix"):
        from serpens.distribution.windows import signed
        signed(artifact)
    hook(config, "after_build", format, artifact)
    return artifact


def _build(config, plan, output, format, loader):
    from serpens.notification_identity import enabled, load_plugin
    if enabled(config):
        load_plugin(plan).Settings(config)
    output = output.resolve()
    if output == config.root:
        raise ValueError("Use a separate output directory inside or outside the project")
    output.mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin":
        from serpens.distribution.macos import build_macos
        return build_macos(config, plan, output, format)
    name = f"{config.package_id}-{config.version}-{config.mode}"
    with tempfile.TemporaryDirectory(prefix=".staging-", dir=output) as directory:
        bundle = Path(directory) / "bundle"
        stage(config, plan, bundle, loader=loader, omit=output, format=format)
        if format == "bundle":
            destination = output / name
            publish_directory(bundle, destination)
            return destination
        if sys.platform == "win32" and format == "installer":
            from serpens.build_windows import build_installer
            icon = config.windows_icon.relative_to(config.root) if config.windows_icon is not None else None
            return build_installer(bundle, output / f"{name}-setup.exe", config.package_id, config.version,
                                   title=config.title, icon=icon, settings=config.build, notifications=enabled(config))
        if sys.platform == "linux" and format in ("appimage", "rpm", "flatpak", "snap", "aur"):
            from serpens.distribution.linux import build_linux
            return build_linux(config, bundle, output, format)
        if sys.platform == "win32" and format in ("msi", "msix"):
            from serpens.distribution.windows import build_windows_package
            return build_windows_package(config, bundle, output, format)
        if sys.platform == "linux" and format == "deb":
            from serpens.build_deb import build_deb
            icon = config.linux_icon.relative_to(config.root) if config.linux_icon is not None else None
            return build_deb(bundle, output / f"{name}-amd64.deb",
                             package_id=config.package_id, version=config.version, title=config.title, icon=icon,
                             settings=config.build)
        raise ValueError(f"{format} is not available on {sys.platform}")
