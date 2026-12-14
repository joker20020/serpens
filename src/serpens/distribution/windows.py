"""WiX v5 and Windows SDK packaging of the already staged Python environment."""

from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile
from uuid import uuid5, NAMESPACE_URL
from xml.etree import ElementTree as ET

from serpens.notification_identity import enabled, scheme

node = ET.SubElement


def tool(variable, program):
    path = os.getenv(variable) or shutil.which(program)
    if not path or not Path(path).is_file():
        raise ValueError(f"Install {program} or specify {variable}")
    return str(Path(path).resolve())


def signed(path):
    """Opt in using a certificate already present in the Windows certificate store."""
    fingerprint = os.getenv("SERPENS_SIGN_THUMBPRINT")
    if not fingerprint:
        return path
    if not re.fullmatch("[0-9A-Fa-f]{40}", fingerprint):
        raise ValueError("Expected a Windows certificate SHA1 thumbprint")
    exe = tool("SERPENS_SIGNTOOL", "signtool.exe")
    args = [exe, "sign", "/sha1", fingerprint, "/fd", "SHA256"]
    if url := os.getenv("SERPENS_TIMESTAMP_URL"):
        if not url.startswith("https://"):
            raise ValueError("Use an HTTPS timestamp service")
        args.extend(["/tr", url, "/td", "SHA256"])
    subprocess.run([*args, str(path)], check=True, timeout=180)
    subprocess.run([exe, "verify", "/pa", str(path)], check=True, timeout=60)
    return path


def _wix(config, bundle):
    user = config.installation("msi")["scope"] == "currentUser"
    hive = "HKCU" if user else "HKLM"
    name = config.title or config.package_id
    root = ET.Element("Wix", xmlns="http://wixtoolset.org/schemas/v4/wxs")
    package = node(root, "Package", Name=name, Manufacturer=config.build.maintainer,
                   Version=config.version, Scope="perUser" if user else "perMachine",
                   UpgradeCode=str(uuid5(NAMESPACE_URL, "serpens:" + config.identifier + ":" + hive)))
    node(package, "MajorUpgrade", DowngradeErrorMessage="A newer version is already installed.")
    node(package, "MediaTemplate", EmbedCab="yes")
    directory = node(package, "StandardDirectory", Id="LocalAppDataFolder" if user else "ProgramFiles64Folder")
    if user:
        directory = node(directory, "Directory", Id="USERAPPS", Name="Programs")
    node(directory, "Directory", Id="APPDIR", Name=config.package_id)
    feature = node(package, "Feature", Id="Main", Title=name)
    group = node(node(root, "Fragment"), "ComponentGroup", Id="Payload", Directory="APPDIR")
    node(group, "Files", Include=str(bundle / "**"))
    node(feature, "ComponentGroupRef", Id="Payload")
    component = node(group, "Component", Id="ApplicationRegistration", Guid="*")
    node(component, "RegistryValue", Root=hive, Key="Software\\Serpens\\" + config.package_id,
         Name="BundleDirectory", Type="string", Value="[APPDIR]", KeyPath="yes")
    target = r"[APPDIR]runtime\pythonw.exe"
    args = '-I -B "[APPDIR]launch.py"'
    node(component, "Shortcut", Id="StartLink", Directory="ProgramMenuFolder", Name=config.package_id,
         Target=target, Arguments=args, WorkingDirectory="APPDIR")
    node(package, "StandardDirectory", Id="ProgramMenuFolder")

    if user:
        node(package, "CustomAction", Id="CleanSerpensCache", Directory="APPDIR",
             ExeCommand=f'"{target}" {args} --serpens-uninstall-cleanup', Execute="deferred",
             Impersonate="yes", Return="ignore")
        node(node(package, "InstallExecuteSequence"), "Custom", Action="CleanSerpensCache",
             Before="RemoveFiles", Condition='REMOVE="ALL" AND NOT UPGRADINGPRODUCTCODE')

    def value(key, data, entry=None):
        attrs = {"Name": entry} if entry else {}
        node(component, "RegistryValue", Root=hive, Key="Software\\Classes\\" + key,
             Type="string", Value=data, **attrs)

    def handler(key, kind):
        value(key + r"\shell\open\command", f'"{target}" {args} --serpens-open {kind} "%1"')
        if kind != "file":
            value(key, "", "URL Protocol")

    for file in config.build.file_associations:
        prog = f"Serpens.{config.package_id}.{file.id}"
        handler(prog, "file")
        value(prog, file.name)
        for ext in file.extensions:
            value("." + ext + r"\OpenWithProgids", "", prog)
    for protocol in config.build.protocols:
        for key in protocol.schemes:
            handler(key, "url")
    if enabled(config):
        from serpens.notification_identity import identity
        key = "AppUserModelId\\" + config.identifier
        value(key, name, "DisplayName")
        value(key, "[APPDIR]", "SerpensOwner")
        value(key, "[APPDIR]app\\" + identity(config)["icon"].replace("/", "\\"), "IconUri")
        handler(scheme(config.identifier), "notification")
    return root


def _msix(config):
    package_id = os.environ.get("SERPENS_MSIX_IDENTITY", config.identifier)
    publisher = os.environ.get("SERPENS_MSIX_PUBLISHER")
    if not publisher or not publisher.startswith("CN="):
        raise ValueError("Set SERPENS_MSIX_PUBLISHER to the certificate subject")
    if not re.fullmatch(r"[a-zA-Z0-9.-]{3,50}", package_id):
        raise ValueError("Set a valid SERPENS_MSIX_IDENTITY")
    name = config.title or config.package_id
    root = ET.Element("Package", {
        "xmlns": "http://schemas.microsoft.com/appx/manifest/foundation/windows10",
        "xmlns:uap": "http://schemas.microsoft.com/appx/manifest/uap/windows10",
        "xmlns:uap10": "http://schemas.microsoft.com/appx/manifest/uap/windows10/10",
        "xmlns:rescap": "http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities",
        "IgnorableNamespaces": "uap uap10 rescap",
    })
    node(root, "Identity", Name=package_id, Publisher=publisher, ProcessorArchitecture="x64",
         Version=config.version + ".0")
    props = node(root, "Properties")
    node(props, "DisplayName").text = name
    node(props, "PublisherDisplayName").text = config.build.maintainer
    node(props, "Logo").text = r"Assets\150x150.png"
    node(node(root, "Dependencies"), "TargetDeviceFamily", Name="Windows.Desktop",
         MinVersion="10.0.22000.0", MaxVersionTested="10.0.26100.0")
    resources = node(root, "Resources")
    for language in config.build.installer.languages:
        node(resources, "Resource", Language=language)
    app = node(node(root, "Applications"), "Application", Id="Serpens", Executable=r"runtime\pythonw.exe",
               EntryPoint="Windows.FullTrustApplication",
               **{"uap10:Parameters": "-I -B -m serpens.distribution.msix"})
    node(app, "uap:VisualElements", DisplayName=name, Description=config.build.description or name,
         BackgroundColor="transparent", Square150x150Logo=r"Assets\150x150.png",
         Square44x44Logo=r"Assets\44x44.png")
    if config.build.file_associations or config.build.protocols:
        extensions = node(app, "Extensions")
        for file in config.build.file_associations:
            ext = node(extensions, "uap:Extension", Category="windows.fileTypeAssociation")
            assoc = node(ext, "uap:FileTypeAssociation", Name=file.id)
            types = node(assoc, "uap:SupportedFileTypes")
            for extension in file.extensions:
                node(types, "uap:FileType").text = "." + extension
        for protocol in config.build.protocols:
            for key in protocol.schemes:
                ext = node(extensions, "uap:Extension", Category="windows.protocol")
                node(ext, "uap:Protocol", Name=key)
    node(node(root, "Capabilities"), "rescap:Capability", Name="runFullTrust")
    return root


def build_windows_package(config, bundle, output, format):
    from serpens.tooling.build import make_icons
    if config.build.license and config.build.license.require_acceptance:
        raise ValueError("Use the NSIS installer for mandatory license consent")
    name = f"{config.package_id}-{config.version}-{config.mode}.{format}"
    with tempfile.TemporaryDirectory(dir=output) as temp:
        directory = Path(temp)
        path = directory / name
        if format == "msi":
            source = directory / "package.wxs"
            ET.ElementTree(_wix(config, bundle)).write(source, encoding="utf-8", xml_declaration=True)
            cmd = [tool("SERPENS_WIX", "wix.exe"), "build", str(source), "-arch", "x64", "-o", str(path)]
        else:
            if enabled(config):
                raise ValueError("MSIX notification identity is not supported yet")
            manifest = _msix(config)
            make_icons(config.linux_icon or config.windows_icon or config.root / "sdk/serpens.png", bundle / "Assets")
            ET.ElementTree(manifest).write(bundle / "AppxManifest.xml", encoding="utf-8", xml_declaration=True)
            cmd = [tool("SERPENS_MAKEAPPX", "makeappx.exe"), "pack", "/d", str(bundle), "/p", str(path), "/o"]
        subprocess.run(cmd, cwd=directory, check=True, timeout=600)
        path.replace(output / name)
    return output / name
