"""Build a per-user Windows installer with the local NSIS compiler."""

import hashlib
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import tempfile


def _literal(path):
    return str(path).replace("$", "$$").replace('"', '$\\"')


def _script(bundle, target, package_id, version, payload, *, title=None, icon=None):
    files = _literal(bundle / "*")
    output = _literal(target)
    name = _literal(title or package_id)
    registration = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{package_id}"
    installer_icons = shortcut_icon = ""
    display_icon = rf'  DeleteRegValue HKCU "{registration}" "DisplayIcon"' + "\n  ClearErrors\n"
    if icon is not None:
        build_icon = _literal(bundle / "app" / icon)
        installed_icon = rf"$INSTDIR\{payload}\app\{_literal(PureWindowsPath(icon))}"
        installer_icons = f'Icon "{build_icon}"\nUninstallIcon "{build_icon}"\n'
        shortcut_icon = f' "{installed_icon}" 0'
        display_icon = rf'  WriteRegStr HKCU "{registration}" "DisplayIcon" "$\"{installed_icon}$\",0"' + "\n"
    return rf'''Unicode true
!include "FileFunc.nsh"
Name "{name} {version}"
{installer_icons}OutFile "{output}"
InstallDir "$LOCALAPPDATA\Programs\{package_id}"
InstallDirRegKey HKCU "{registration}" "InstallLocation"
RequestExecutionLevel user
Page directory
Page instfiles
UninstPage uninstConfirm
UninstPage instfiles
SetCompressor /SOLID lzma
Var PreviousPayload
Var UpdateFrom

Section
  ${{GetParameters}} $0
  ${{GetOptions}} "$0" "/SERPENS-FROM=" $UpdateFrom
  IfErrors lock_install
  ${{GetOptions}} "$0" "/SERPENS-PID=" $1
  IfErrors update_failed
  IntCmp $1 0 update_failed update_failed
  System::Call 'kernel32::OpenProcess(i 0x00100000, i 0, i r1) p .r2 ?e'
  Pop $3
  StrCmp $2 "0" process_gone
  System::Call 'kernel32::WaitForSingleObject(p r2, i 60000) i .r3'
  System::Call 'kernel32::CloseHandle(p r2)'
  StrCmp $3 "0" lock_install update_failed
process_gone:
  StrCmp $3 "87" lock_install update_failed
lock_install:
  System::Call 'kernel32::SetLastError(i 0)'
  System::Call 'kernel32::CreateMutexW(p 0, i 0, w "Local\serpens-install-{package_id}") p .r2 ?e'
  Pop $3
  StrCmp $2 "0" update_failed
  StrCmp $3 "183" update_failed
  ReadRegStr $0 HKCU "{registration}" "InstallLocation"
  StrCmp $0 "" install_here
  StrCmp $0 "$INSTDIR" install_here
  MessageBox MB_OK|MB_ICONSTOP "Uninstall the existing application before changing its installation directory." /SD IDOK
  SetErrorLevel 3
  Abort
install_here:
  ReadRegStr $PreviousPayload HKCU "{registration}" "BundleDirectory"
  StrCmp $UpdateFrom "" extract
  StrCmp $PreviousPayload "$INSTDIR\$UpdateFrom" extract update_failed
extract:
  StrCmp $PreviousPayload "$INSTDIR\{payload}" verify_active
  ClearErrors
  SetOutPath "$INSTDIR\{payload}"
  File /r "{files}"
  IfErrors extraction_failed
  ClearErrors
  ExecWait '"$INSTDIR\{payload}\runtime\python.exe" -I -B "$INSTDIR\{payload}\launch.py" --ensure-runtime' $0
  IfErrors no_runtime
  StrCmp $0 "0" runtime_ready
no_runtime:
  MessageBox MB_OK|MB_ICONSTOP "Serpens could not access or install the WebView2 Evergreen Runtime. Check your connection or install the Microsoft runtime and retry." /SD IDOK
  StrCpy $0 2
  Goto discard_payload
extraction_failed:
  MessageBox MB_OK|MB_ICONSTOP "Serpens could not extract all application files." /SD IDOK
  StrCpy $0 4
discard_payload:
  SetOutPath "$INSTDIR"
  RMDir /r "$INSTDIR\{payload}"
  SetErrorLevel $0
  Abort
verify_active:
  ClearErrors
  ExecWait '"$INSTDIR\{payload}\runtime\python.exe" -I -B "$INSTDIR\{payload}\launch.py" --ensure-runtime' $0
  IfErrors active_unavailable
  StrCmp $0 "0" done
active_unavailable:
  MessageBox MB_OK|MB_ICONSTOP "The active installation could not access or install the WebView2 Evergreen Runtime." /SD IDOK
  SetErrorLevel 2
  Abort
runtime_ready:
  SetOutPath "$INSTDIR"
  ClearErrors
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  IfErrors publication_failed
  WriteRegStr HKCU "{registration}" "DisplayName" "{name}"
  WriteRegStr HKCU "{registration}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "{registration}" "DisplayVersion" "{version}"
  WriteRegStr HKCU "{registration}" "InstallLocation" "$INSTDIR"
  IfErrors publication_failed
{display_icon}  CreateShortCut "$SMPROGRAMS\{package_id}.lnk" "$INSTDIR\{payload}\runtime\pythonw.exe" '-I -B "$INSTDIR\{payload}\launch.py"'{shortcut_icon}
  IfErrors publication_failed
  WriteRegStr HKCU "{registration}" "BundleDirectory" "$INSTDIR\{payload}"
  IfErrors publication_failed
  ${{GetParent}} "$PreviousPayload" $0
  StrCmp $0 "$INSTDIR" 0 done
  ${{GetFileName}} "$PreviousPayload" $0
  StrCpy $1 $0 8
  StrCmp $1 "payload-" 0 done
  StrLen $1 $0
  StrCmp $1 24 0 done
  IfFileExists "$PreviousPayload\manifest.json" 0 done
  RMDir /r /REBOOTOK "$PreviousPayload"
  Goto done
publication_failed:
  MessageBox MB_OK|MB_ICONSTOP "Serpens could not register the installation." /SD IDOK
  SetErrorLevel 3
  Abort
update_failed:
  SetErrorLevel 5
  Abort
done:
  StrCmp $UpdateFrom "" finished
  SetOutPath "$INSTDIR"
  Exec '"$INSTDIR\{payload}\runtime\pythonw.exe" -I -B "$INSTDIR\{payload}\launch.py"'
finished:
SectionEnd

Section "Uninstall"
  ReadRegStr $0 HKCU "{registration}" "InstallLocation"
  StrCmp $0 "$INSTDIR" 0 remove_local
  Delete "$SMPROGRAMS\{package_id}.lnk"
  DeleteRegKey HKCU "{registration}"
remove_local:
  RMDir /r /REBOOTOK "$INSTDIR\{payload}"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
'''


def build_installer(bundle: Path, output: Path, package_id: str, version: str, *,
                    title: str | None = None, icon: Path | None = None) -> Path:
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
        environment["TEMP"] = environment["TMP"] = str(temporary)
        target = temporary / output.name
        script = temporary / "install.nsi"
        script.write_text(_script(bundle, target, package_id, version, f"payload-{token}", title=title, icon=icon),
                          encoding="utf-8-sig")
        subprocess.run([str(compiler), "/V2", str(script)], env=environment, check=True, timeout=180)
        target.replace(output)
    return output
