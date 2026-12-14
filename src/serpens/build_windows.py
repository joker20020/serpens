"""Build a per-user Windows installer with the local NSIS compiler."""

import hashlib
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import tempfile

from serpens.config import BuildSettings


def _literal(path):
    return str(path).replace("$", "$$").replace('"', '$\\"')


def _script(bundle, target, package_id, version, payload, *, title=None, icon=None, settings=BuildSettings()):
    files = _literal(bundle / "*")
    output = _literal(target)
    name = _literal(title or package_id)
    registration = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{package_id}"
    installer_icons = shortcut_icon = ""
    display_icon = rf'  DeleteRegValue HKCU "{registration}" "DisplayIcon"' + "\n  ClearErrors\n"
    if icon is not None:
        build_icon = _literal(bundle / "app" / icon)
        installed_icon = rf"$INSTDIR\{payload}\app\{_literal(PureWindowsPath(icon))}"
        installer_icons = f'!define MUI_ICON "{build_icon}"\n!define MUI_UNICON "{build_icon}"\n'
        shortcut_icon = f' "{installed_icon}" 0'
        display_icon = rf'  WriteRegStr HKCU "{registration}" "DisplayIcon" "$\"{installed_icon}$\",0"' + "\n"
    return rf'''Unicode true
!include "FileFunc.nsh"
!include "MUI2.nsh"
!include "Sections.nsh"
Name "{name} {version}"
{installer_icons}OutFile "{output}"
InstallDir "$LOCALAPPDATA\Programs\{package_id}"
InstallDirRegKey HKCU "{registration}" "InstallLocation"
RequestExecutionLevel user
SetCompressor /SOLID lzma
Var PreviousPayload
Var UpdateFrom
Var OldStartTarget
Var OldDesktopTarget
Var StartTarget
Var DesktopTarget

!insertmacro MUI_PAGE_WELCOME
!define MUI_COMPONENTSPAGE_NODESC
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "Launch {name}"
!define MUI_FINISHPAGE_RUN_FUNCTION LaunchApp
!define MUI_PAGE_CUSTOMFUNCTION_PRE SkipUpdaterFinish
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Section "Start menu shortcut" StartMenu
SectionEnd
Section /o "Desktop shortcut" Desktop
SectionEnd

Function .onInit
  ReadRegDWORD $0 HKCU "{registration}" "StartMenuShortcut"
  StrCmp $0 "0" 0 +2
  SectionSetFlags ${{StartMenu}} 0
  ReadRegDWORD $0 HKCU "{registration}" "DesktopShortcut"
  StrCmp $0 "1" 0 +2
  SectionSetFlags ${{Desktop}} ${{SF_SELECTED}}
FunctionEnd

Function LaunchApp
  SetOutPath "$INSTDIR"
  Exec '"$INSTDIR\{payload}\runtime\pythonw.exe" -I -B "$INSTDIR\{payload}\launch.py"'
FunctionEnd

Function SkipUpdaterFinish
  StrCmp $UpdateFrom "" +2
  Abort
FunctionEnd

; Older installations only recorded the choice. Infer their last target once.
!macro ReadTarget preference legacyDefault target
  ReadRegStr ${{target}} HKCU "{registration}" "${{preference}}Target"
  ${{If}} ${{target}} == ""
    StrCpy ${{target}} "-"
    ${{If}} $PreviousPayload != ""
      ReadRegDWORD $0 HKCU "{registration}" "${{preference}}"
      ${{If}} ${{Errors}}
        StrCpy $0 ${{legacyDefault}}
      ${{EndIf}}
      ${{If}} $0 = 1
        StrCpy ${{target}} $PreviousPayload
      ${{EndIf}}
    ${{EndIf}}
  ${{EndIf}}
  ClearErrors
!macroend

!macro ApplyShortcut section preference folder oldTarget currentTarget
  StrCpy ${{currentTarget}} ${{oldTarget}}
  SectionGetFlags ${{section}} $0
  IntOp $0 $0 & ${{SF_SELECTED}}
  WriteRegDWORD HKCU "{registration}" "${{preference}}" $0
  ClearErrors
  ${{If}} $0 = 1
    CreateShortCut "${{folder}}\{package_id}.lnk" "$INSTDIR\{payload}\runtime\pythonw.exe" '-I -B "$INSTDIR\{payload}\launch.py"'{shortcut_icon}
    ${{IfNot}} ${{Errors}}
      StrCpy ${{currentTarget}} "$INSTDIR\{payload}"
    ${{EndIf}}
  ${{ElseIf}} ${{oldTarget}} != "-"
    ; ERROR_FILE_NOT_FOUND is success. An unavailable redirected folder is retryable.
    System::Call 'kernel32::DeleteFileW(w "${{folder}}\{package_id}.lnk") i .r1 ?e'
    Pop $2
    ${{If}} $1 = 1
    ${{OrIf}} $2 = 2
      StrCpy ${{currentTarget}} "-"
    ${{Else}}
      SetErrors
    ${{EndIf}}
  ${{EndIf}}
  ${{If}} ${{Errors}}
    DetailPrint "Could not update ${{folder}}\{package_id}.lnk. Run the installer again to retry."
  ${{EndIf}}
  WriteRegStr HKCU "{registration}" "${{preference}}Target" ${{currentTarget}}
  ClearErrors
!macroend

; Only delete a verified sibling payload after all managed links have moved off it.
!macro DefineCleanup prefix
Function ${{prefix}}CleanupPayload
  Pop $2
  StrCmp $2 "-" finished
  StrCmp $2 "$INSTDIR\{payload}" finished
  StrCmp $2 $StartTarget finished
  StrCmp $2 $DesktopTarget finished
  ${{GetParent}} "$2" $0
  StrCmp $0 "$INSTDIR" 0 finished
  ${{GetFileName}} "$2" $0
  StrCpy $1 $0 8
  StrCmp $1 "payload-" 0 finished
  StrLen $1 $0
  StrCmp $1 24 0 finished
  IfFileExists "$2\manifest.json" 0 finished
  RMDir /r /REBOOTOK "$2"
finished:
FunctionEnd
!macroend
!insertmacro DefineCleanup ""
!insertmacro DefineCleanup "un."

Section "Application files"
  SectionIn RO
  ${{GetParameters}} $0
  ${{GetOptions}} "$0" "/SERPENS-FROM=" $UpdateFrom
  IfErrors lock_install
  ${{GetOptions}} "$0" "/SERPENS-PID=" $1
  IfErrors update_failed
  IntCmp $1 0 update_failed update_failed
  System::Call 'kernel32::OpenProcess(i 0x00100000, i 0, i r1) p .r2 ?e'
  Pop $3
  StrCmp $2 "0" process_gone
  System::Call 'kernel32::WaitForSingleObject(p r2, i {settings.update_exit_timeout_ms}) i .r3'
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
  StrCmp $0 "0" runtime_ready
active_unavailable:
  MessageBox MB_OK|MB_ICONSTOP "The active installation could not access or install the WebView2 Evergreen Runtime." /SD IDOK
  SetErrorLevel 2
  Abort
runtime_ready:
  !insertmacro ReadTarget "StartMenuShortcut" 1 $OldStartTarget
  !insertmacro ReadTarget "DesktopShortcut" 0 $OldDesktopTarget
  SetOutPath "$INSTDIR"
  ClearErrors
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  IfErrors publication_failed
  WriteRegStr HKCU "{registration}" "DisplayName" "{name}"
  WriteRegStr HKCU "{registration}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "{registration}" "DisplayVersion" "{version}"
  WriteRegStr HKCU "{registration}" "InstallLocation" "$INSTDIR"
  IfErrors publication_failed
{display_icon}  WriteRegStr HKCU "{registration}" "BundleDirectory" "$INSTDIR\{payload}"
  IfErrors publication_failed
  !insertmacro ApplyShortcut ${{StartMenu}} "StartMenuShortcut" "$SMPROGRAMS" $OldStartTarget $StartTarget
  !insertmacro ApplyShortcut ${{Desktop}} "DesktopShortcut" "$DESKTOP" $OldDesktopTarget $DesktopTarget
  Push $PreviousPayload
  Call CleanupPayload
  Push $OldStartTarget
  Call CleanupPayload
  Push $OldDesktopTarget
  Call CleanupPayload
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
  Call LaunchApp
finished:
SectionEnd

Section "Uninstall"
  ReadRegStr $0 HKCU "{registration}" "InstallLocation"
  StrCmp $0 "$INSTDIR" 0 remove_local
  ReadRegStr $PreviousPayload HKCU "{registration}" "BundleDirectory"
  !insertmacro ReadTarget "StartMenuShortcut" 1 $OldStartTarget
  !insertmacro ReadTarget "DesktopShortcut" 0 $OldDesktopTarget
  StrCmp $OldStartTarget "-" +2
  Delete "$SMPROGRAMS\{package_id}.lnk"
  StrCmp $OldDesktopTarget "-" +2
  Delete "$DESKTOP\{package_id}.lnk"
  Push $OldStartTarget
  Call un.CleanupPayload
  Push $OldDesktopTarget
  Call un.CleanupPayload
  DeleteRegKey HKCU "{registration}"
remove_local:
  RMDir /r /REBOOTOK "$INSTDIR\{payload}"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
'''


def build_installer(bundle: Path, output: Path, package_id: str, version: str, *,
                    title: str | None = None, icon: Path | None = None,
                    settings: BuildSettings = BuildSettings()) -> Path:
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
        script.write_text(_script(bundle, target, package_id, version, f"payload-{token}", title=title, icon=icon,
                                  settings=settings),
                          encoding="utf-8-sig")
        subprocess.run([str(compiler), "/V2", str(script)], env=environment, check=True, timeout=settings.nsis_timeout_seconds)
        target.replace(output)
    return output
