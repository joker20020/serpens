"""Build a per-user Windows installer with the local NSIS compiler."""

import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


def _literal(path):
    return str(path).replace("$", "$$").replace('"', '$\\"')


def _script(bundle, target, package_id, version, payload):
    files = _literal(bundle / "*")
    output = _literal(target)
    return rf'''Unicode true
Name "{package_id} {version}"
OutFile "{output}"
InstallDir "$LOCALAPPDATA\Programs\{package_id}"
RequestExecutionLevel user
Page directory
Page instfiles
UninstPage uninstConfirm
UninstPage instfiles
SetCompressor /SOLID lzma

Function .onInit
  SetRegView 32
  ReadRegStr $0 HKLM "Software\Microsoft\EdgeUpdate\Clients\{{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}}" "pv"
  StrCmp $0 "" user_install
  StrCmp $0 "0.0.0.0" user_install check_done
user_install:
  ReadRegStr $0 HKCU "Software\Microsoft\EdgeUpdate\Clients\{{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}}" "pv"
  StrCmp $0 "" missing
  StrCmp $0 "0.0.0.0" missing check_done
missing:
  MessageBox MB_OK|MB_ICONSTOP "Install Microsoft Edge WebView2 Evergreen Runtime before continuing." /SD IDOK
  SetErrorLevel 2
  Abort
check_done:
FunctionEnd

Section
  SetOutPath "$INSTDIR\{payload}"
  File /r "{files}"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortCut "$SMPROGRAMS\{package_id}.lnk" "$INSTDIR\{payload}\runtime\pythonw.exe" '-I -B "$INSTDIR\{payload}\launch.py"'
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\{package_id}" "DisplayName" "{package_id}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\{package_id}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\{package_id}" "DisplayVersion" "{version}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\{package_id}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\{package_id}" "BundleDirectory" "$INSTDIR\{payload}"
SectionEnd

Section "Uninstall"
  Delete "$SMPROGRAMS\{package_id}.lnk"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\{package_id}"
  RMDir /r "$INSTDIR\{payload}"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
'''


def build_installer(bundle: Path, output: Path, package_id: str, version: str) -> Path:
    if not re.fullmatch(r"[a-z][a-z0-9-]+", package_id) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("Invalid installer name or version")
    configured = os.getenv("SERPENS_MAKENSIS")
    compiler = Path(configured or shutil.which("makensis") or
                    Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "NSIS" / "makensis.exe")
    if not compiler.is_file():
        raise ValueError("Install NSIS or set SERPENS_MAKENSIS to makensis.exe")
    compiler = compiler.resolve()
    environment = os.environ.copy()
    share = compiler.parent.parent / "share" / "nsis"
    if share.is_dir():
        environment.setdefault("NSISDIR", str(share))
    token = hashlib.sha256((bundle / "manifest.json").read_bytes()).hexdigest()[:16]
    with tempfile.TemporaryDirectory(prefix=".nsis-", dir=output.parent) as directory:
        temporary = Path(directory)
        target = temporary / output.name
        script = temporary / "install.nsi"
        script.write_text(_script(bundle, target, package_id, version, f"payload-{token}"),
                          encoding="utf-8-sig")
        subprocess.run([str(compiler), "/V2", str(script)], env=environment, check=True, timeout=180)
        target.replace(output)
    return output
