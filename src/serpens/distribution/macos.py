"""Build a native macOS application from a uv standalone CPython installation."""

from importlib import metadata
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import sysconfig
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from serpens._files import publish_directory
from serpens.bundle import _copy, _launcher, _serpens_pth, check_site, copy_project, write_manifest
from serpens.ipc.authority import Peer


def _run(*args):
    subprocess.run(list(map(str, args)), timeout=1200, check=True)


def _metadata(config):
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9.-]*", config.identifier):
        raise ValueError("Use a macOS bundle identifier containing only letters, digits, periods and hyphens")
    info = dict(CFBundleIdentifier=config.identifier, CFBundleExecutable=config.package_id,
                CFBundleName=config.title or config.package_id, CFBundlePackageType="APPL",
                CFBundleShortVersionString=config.version, CFBundleVersion=config.version,
                CFBundleDevelopmentRegion="en", NSHighResolutionCapable=True,
                CFBundleInfoDictionaryVersion="6.0")
    if config.build.localized_names:
        info["CFBundleLocalizations"] = list(config.build.localized_names)
    if ("geolocation", "serpens-geolocation") in config.plugins:
        reason = config.plugin_options["geolocation"].get("usage_description")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("Set plugins.geolocation.options.usage_description for macOS location consent")
        info.update(NSLocationUsageDescription=reason, NSLocationWhenInUseUsageDescription=reason)
    documents, types = [], []
    for item in config.build.file_associations:
        identifier = f"{config.identifier}.{item.id.replace('_', '-')}"
        tags = {"public.filename-extension": list(item.extensions)}
        if item.mime:
            tags["public.mime-type"] = item.mime
        documents.append(dict(CFBundleTypeName=item.name, CFBundleTypeRole="Viewer",
                              LSHandlerRank="Alternate", LSItemContentTypes=[identifier]))
        types.append(dict(UTTypeIdentifier=identifier, UTTypeDescription=item.name,
                          UTTypeConformsTo=["public.data"], UTTypeTagSpecification=tags))
    if documents:
        info.update(CFBundleDocumentTypes=documents, UTImportedTypeDeclarations=types)
    if config.build.protocols:
        info["CFBundleURLTypes"] = [
            dict(CFBundleURLName=f"{config.identifier}.{item.id}", CFBundleURLSchemes=list(item.schemes),
                 CFBundleTypeRole="Viewer") for item in config.build.protocols
        ]
    return info


def _resources(config, resources):
    for language, name in config.build.localized_names.items():
        folder = resources / f"{language}.lproj"
        folder.mkdir(parents=True, exist_ok=True)
        display = json.dumps(name, ensure_ascii=False)
        (folder / "InfoPlist.strings").write_text(
            f'"CFBundleDisplayName" = {display};\n"CFBundleName" = {display};\n', encoding="utf-16")
    license = config.build.license
    if license:
        for language, path in {"": license.default, **license.localized}.items():
            folder = resources / f"{language}.lproj" if language else resources
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "License.txt").write_bytes(license.read(config.root, path)[0])


def _native_runtime(config, site, bundle, contents):
    version = f"{sys.version_info.major}.{sys.version_info.minor}"
    lib = Path(sysconfig.get_config_var("LIBDIR")) / f"libpython{version}.dylib"
    if not lib.is_file() or sysconfig.get_config_var("PYTHONFRAMEWORK"):
        raise ValueError("Use a uv-managed standalone CPython with a shared libpython dylib")
    runtime = bundle / "runtime"
    library = runtime / "lib" / f"python{version}"
    bin_dir = runtime / "bin"
    bin_dir.mkdir(parents=True)
    python = bin_dir / "python3"
    shutil.copy2(Path(sys._base_executable).resolve(), python)
    _copy(Path(sysconfig.get_path("stdlib")), library,
          exclude={"site-packages", "__pycache__"}, check_links=False)
    target_site = library / "site-packages"
    _copy(site, target_site, exclude=_serpens_pth | {"__pycache__"})
    if any((site / name).exists() for name in _serpens_pth):
        _copy(Path(__file__).resolve().parents[1], target_site / "serpens", exclude={"__pycache__"})
    for marker in target_site.glob("*.dist-info/direct_url.json"):
        marker.unlink()
    from serpens.tooling.build import validate_payload
    copy_project(config.root, bundle / "app", omit=contents.parents[2])
    validate_payload(config, bundle / "app")
    (bundle / "launch.py").write_text(_launcher, encoding="utf-8")
    for shared in lib.parent.glob("*.dylib"):
        shutil.copy2(shared.resolve(), runtime / "lib" / shared.name)
    packaged = runtime / "lib" / lib.name
    _run("install_name_tool", "-id", "@rpath/" + lib.name, packaged)
    rpath = "@executable_path/../Resources/serpens/runtime/lib"
    _run("xcrun", "clang", "-I", sysconfig.get_path("include"), Path(__file__).with_name("mac_launcher.c"),
         packaged, "-Wl,-rpath," + rpath, "-o", contents / "MacOS" / config.package_id)
    # Keep subprocesses and worker interpreters independent of the build machine.
    libraries = subprocess.check_output(["otool", "-L", python], text=True)
    for line in libraries.splitlines()[1:]:
        original = line.strip().split(" (", 1)[0]
        if Path(original).name == lib.name:
            local = "@executable_path/../lib/" + lib.name
            if original != local:
                _run("install_name_tool", "-change", original, local, python)


def _icon(source, resources, work):
    iconset = work / "app.iconset"
    iconset.mkdir()
    for size in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            name = f"icon_{size}x{size}" + ("@2x" if scale == 2 else "") + ".png"
            _run("sips", "-z", size * scale, size * scale, source, "--out", iconset / name)
    _run("iconutil", "-c", "icns", iconset, "-o", resources / "app.icns")


def _store_files(config, contents, work):
    profile = Path(os.environ.get("SERPENS_MAC_STORE_PROFILE", "")).resolve()
    entitlements = Path(os.environ.get("SERPENS_MAC_STORE_ENTITLEMENTS", "")).resolve()
    for source in (profile, entitlements):
        if not source.is_file() or source.is_relative_to(config.root):
            raise ValueError("Set SERPENS_MAC_STORE_PROFILE and SERPENS_MAC_STORE_ENTITLEMENTS outside the app")
    decoded = plistlib.loads(subprocess.check_output(["security", "cms", "-D", "-i", profile], timeout=60))
    rights = plistlib.loads(entitlements.read_bytes())
    if (("geolocation", "serpens-geolocation") in config.plugins
            and rights.get("com.apple.security.personal-information.location") is not True):
        raise ValueError("Geolocation requires the com.apple.security.personal-information.location entitlement")
    key = "com.apple.application-identifier"
    app_id = rights.get(key)
    granted = decoded.get("Entitlements", {}).get(key)
    owners = decoded.get("TeamIdentifier", [])
    if (not owners or app_id != owners[0] + "." + config.identifier or granted not in (app_id, owners[0] + ".*")
            or rights.get("com.apple.security.app-sandbox") is not True
            or rights.get("com.apple.security.get-task-allow") or rights.get("get-task-allow")):
        raise ValueError("Store profile and sandboxed distribution entitlements must match app.identifier")
    shutil.copyfile(profile, contents / "embedded.provisionprofile")
    child = work / "child.entitlements"
    child.write_bytes(plistlib.dumps({"com.apple.security.app-sandbox": True, "com.apple.security.inherit": True}))
    return entitlements, child


def _sign(path, identity, entitlements=None):
    flags = ["--options", "runtime", "--timestamp"] if identity != "-" else []
    if entitlements:
        flags += ["--entitlements", entitlements]
    _run("codesign", "--force", "--sign", identity, *flags, path)


def _package(config, app, destination, work):
    # productbuild inserts the license page before any writes to /Applications.
    component = work / "component.pkg"
    _run("pkgbuild", "--component", app, "--install-location", "/Applications", "--identifier",
         config.identifier, "--version", config.version, component)
    distribution = work / "distribution.xml"
    _run("productbuild", "--synthesize", "--package", component, distribution)
    resources = work / "installer"
    resources.mkdir()
    license = config.build.license
    if license and license.require_acceptance:
        xml = ET.parse(distribution)
        ET.SubElement(xml.getroot(), "license", file="License.txt")
        xml.write(distribution, encoding="utf-8", xml_declaration=True)
        for language, path in {"": license.default, **license.localized}.items():
            directory = resources / f"{language}.lproj" if language else resources
            directory.mkdir(exist_ok=True)
            (directory / "License.txt").write_bytes(license.read(config.root, path)[0])
    signer = os.getenv("SERPENS_MAC_INSTALLER_IDENTITY")
    flags = ["--sign", signer] if signer else []
    _run("productbuild", "--distribution", distribution, "--package-path", work,
         "--resources", resources, *flags, destination)


def _notarize(path, profile, work):
    archive = path
    if path.suffix == ".app":
        archive = work / "notarization.zip"
        _run("ditto", "-c", "-k", "--keepParent", path, archive)
    _run("xcrun", "notarytool", "submit", archive, "--keychain-profile", profile, "--wait")
    _run("xcrun", "stapler", "staple", path)
    _run("xcrun", "stapler", "validate", path)


def build_macos(config, plan, output, format):
    if format not in ("app", "pkg", "dmg", "mas"):
        raise ValueError("macOS supports app, dmg, pkg and mas")
    site = Path(sysconfig.get_path("purelib")).resolve()
    if sys.prefix == sys.base_prefix or not site.is_relative_to(Path(sys.prefix).resolve()):
        raise ValueError("Build from your project's uv environment")
    check_site(site)
    identity = os.getenv("SERPENS_MAC_SIGN_IDENTITY") or "-"
    profile = os.getenv("SERPENS_MAC_NOTARY_PROFILE")
    if profile and (identity == "-" or format == "pkg" and not os.getenv("SERPENS_MAC_INSTALLER_IDENTITY")):
        raise ValueError("Notarization requires explicit signing identities")
    store = format == "mas"
    if store and (identity == "-" or not os.getenv("SERPENS_MAC_INSTALLER_IDENTITY") or profile):
        raise ValueError("Mac App Store builds require both Store signing identities and no Developer ID notarization")
    name = f"{config.package_id}-{config.version}-{config.mode}"
    target = output / (name + (".mas.pkg" if store else "." + format))
    with TemporaryDirectory(dir=output, prefix=".macos-") as directory:
        work = Path(directory)
        app = work / f"{config.package_id}.app"
        contents = app / "Contents"
        resources = contents / "Resources"
        bundle = resources / "serpens"
        (contents / "MacOS").mkdir(parents=True)
        bundle.mkdir(parents=True)
        info = _metadata(config)
        if config.linux_icon:
            _icon(config.linux_icon, resources, work)
            info["CFBundleIconFile"] = "app.icns"
        _resources(config, resources)
        (contents / "Info.plist").write_bytes(plistlib.dumps(info))
        rights, child = _store_files(config, contents, work) if store else (None, None)
        _native_runtime(config, site, bundle, contents)
        for path in sorted(bundle.rglob("*")):
            if path.is_file() and (path.suffix in (".dylib", ".so") or path == bundle / "runtime/bin/python3"):
                _sign(path, identity, child if path == bundle / "runtime/bin/python3" else None)
        write_manifest(bundle, {
            "package_id": config.package_id, "version": config.version, "platform": "macos",
            "arch": platform.machine(), "installation": config.installation(format),
            "mode": config.mode, "python": platform.python_version(), "system_dependencies": ["AppKit", "WebKit"],
            "distributions": sorted(
                ({"name": d.metadata["Name"], "version": d.version} for d in metadata.distributions(path=[str(site)])),
                key=lambda item: item["name"].lower()),
            "plugins": [entry.id for entry in plan.entries],
            "capabilities": {label: plan.authority.describe(Peer(label, "macos", "app")) for label in config.windows},
        })
        _sign(app, identity, rights)
        _run("codesign", "--verify", "--strict", app)
        _run(contents / "MacOS" / config.package_id, "--doctor")
        built = app if format == "app" else work / target.name
        if store:
            _run("productbuild", "--component", app, "/Applications", "--sign",
                 os.environ["SERPENS_MAC_INSTALLER_IDENTITY"], built)
            _run("pkgutil", "--check-signature", built)
        elif format == "pkg":
            _package(config, app, built, work)
        if format == "dmg":
            volume = work / "volume"
            volume.mkdir()
            app.rename(volume / app.name)
            _run("hdiutil", "create", "-volname", config.package_id, "-srcfolder", volume,
                 "-format", "UDZO", built)
            if identity != "-":
                _run("codesign", "--force", "--timestamp", "--sign", identity, built)
        if profile:
            _notarize(built, profile, work)
        if format == "app":
            publish_directory(app, target)
        else:
            built.replace(target)
    return target
