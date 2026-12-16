"""Build a Windows installer with the local NSIS compiler."""

import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import tempfile

from serpens import windows_pages as pages, windows_scope as scope
from serpens.config import BuildSettings
from serpens.windows_pages import literal as _literal


def _script(bundle, target, package_id, version, payload, *, title=None, icon=None, settings=BuildSettings(),
            licenses=None, notifications=False):
    if settings.license and licenses is None:
        raise ValueError("Missing prepared installer license data")
    files = _literal(bundle / "*")
    launcher = _literal(target.parent / "launcher.exe")
    output = _literal(target)
    name = _literal(title or package_id)
    registration = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{package_id}"
    integrations = int(bool(settings.file_associations or settings.protocols or notifications))
    options = settings.installer
    required = licenses and licenses["require_acceptance"]
    language = pages.select_language(options, licenses)
    initialization = scope.render(language, registration, package_id, payload, options.install_mode)
    initialization += "\n" + pages.init_messages(options)
    initialization += scope.render(scope.SELECT + (pages.CONSENT if required else ""),
                                   registration, package_id, payload, options.install_mode)
    prompts = "\n".join(f"Var Init_{key}" for key in pages.INIT_MESSAGES)
    uninstall = scope.render(scope.UNINSTALL, registration, package_id, payload, options.install_mode,
                             pages.uninstaller_language(options))
    launch = scope.render(scope.LAUNCH, registration, package_id, payload, options.install_mode)
    saved_values, snapshot, rollback = scope.publication(registration)
    installer_icons = shortcut_icon = ""
    display_icon = rf'  DeleteRegValue SHCTX "{registration}" "DisplayIcon"' + "\n  ClearErrors\n"
    if icon is not None:
        build_icon = _literal(bundle / "app" / icon)
        installed_icon = rf"$INSTDIR\{payload}\app\{_literal(PureWindowsPath(icon))}"
        installer_icons = f'!define MUI_ICON "{build_icon}"\n!define MUI_UNICON "{build_icon}"\n'
        shortcut_icon = f' "{installed_icon}" 0'
        display_icon = rf'  WriteRegStr SHCTX "{registration}" "DisplayIcon" "$\"{installed_icon}$\",0"' + "\n"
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
{scope.VARIABLES}
{prompts}
{saved_values}

!insertmacro MUI_PAGE_WELCOME
{pages.LICENSE_PAGE if required else ""}
!define MUI_COMPONENTSPAGE_NODESC
!insertmacro MUI_PAGE_COMPONENTS
{scope.DIRECTORY}
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "$(Sp_launch) {name}"
!define MUI_FINISHPAGE_RUN_FUNCTION LaunchApp
!define MUI_PAGE_CUSTOMFUNCTION_PRE SkipUpdaterFinish
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
{pages.language_tables(options, target.parent, licenses)}

Section "$(Sp_start)" StartMenu
SectionEnd
Section /o "$(Sp_desktop)" Desktop
SectionEnd

Function .onInit
  SetRegView 64
  ${{GetParameters}} $Params
{initialization}
  ReadRegDWORD $0 SHCTX "{registration}" "StartMenuShortcut"
  StrCmp $0 "0" 0 +2
  SectionSetFlags ${{StartMenu}} 0
  ReadRegDWORD $0 SHCTX "{registration}" "DesktopShortcut"
  StrCmp $0 "1" 0 +2
  SectionSetFlags ${{Desktop}} ${{SF_SELECTED}}
FunctionEnd

{uninstall}

Function LaunchApp
{launch}
FunctionEnd

Function SkipUpdaterFinish
  StrCmp $UpdateFrom "" +2
  Abort
  StrCmp $Admin "Admin" 0 +3
  StrCmp $ParentToken "" 0 +2
  Abort
FunctionEnd

; Older installations only recorded the choice. Infer their last target once.
!macro ReadTarget preference legacyDefault target
  ReadRegStr ${{target}} SHCTX "{registration}" "${{preference}}Target"
  ${{If}} ${{target}} == ""
    StrCpy ${{target}} "-"
    ${{If}} $PreviousPayload != ""
      ReadRegDWORD $0 SHCTX "{registration}" "${{preference}}"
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
  WriteRegDWORD SHCTX "{registration}" "${{preference}}" $0
  ClearErrors
  ${{If}} $0 = 1
    CreateShortCut "${{folder}}\{package_id}.lnk" "$INSTDIR\{package_id}.exe" ''{shortcut_icon}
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
    DetailPrint "$(Sp_shortcut_error) ${{folder}}\{package_id}.lnk"
  ${{EndIf}}
  WriteRegStr SHCTX "{registration}" "${{preference}}Target" ${{currentTarget}}
  ClearErrors
!macroend

; Only delete a managed version after all managed links have moved off it.
!macro DefineCleanup prefix
Function ${{prefix}}CleanupPayload
  Pop $2
  StrCmp $2 "-" finished
  StrCmp $2 "$INSTDIR\{payload}" finished
  StrCmp $2 $StartTarget finished
  StrCmp $2 $DesktopTarget finished
  ${{GetParent}} "$2" $0
  StrCmp $0 "$INSTDIR\versions" 0 legacy
  ${{GetFileName}} "$2" $0
  IfFileExists "$2\.serpens-{package_id}-$0" verified finished
legacy:
  StrCmp $0 "$INSTDIR" 0 finished
  ${{GetFileName}} "$2" $0
  StrCpy $1 $0 8
  StrCmp $1 "payload-" 0 finished
  StrLen $1 $0
  StrCmp $1 24 0 finished
verified:
  IfFileExists "$2\manifest.json" 0 finished
  RMDir /r /REBOOTOK "$2"
finished:
FunctionEnd
!macroend
!insertmacro DefineCleanup ""
!insertmacro DefineCleanup "un."

Section "$(Sp_files)"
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
  System::Call 'kernel32::CreateMutexW(p 0, i 0, w "Global\serpens-install-{package_id}") p .r2 ?e'
  Pop $3
  StrCmp $2 "0" update_failed
  StrCmp $3 "183" update_failed
  StrCmp $Scope "perMachine" 0 user_locked
  StrCpy $INSTDIR "$PROGRAMFILES64\{package_id}"
  ReadRegStr $0 HKCU "{registration}" "InstallLocation"
  Goto check_other
user_locked:
  ReadRegStr $0 HKLM "{registration}" "InstallLocation"
check_other:
  StrCmp $0 "" 0 crossed_scope
  ReadRegStr $0 SHCTX "{registration}" "InstallLocation"
  StrCmp $0 "" install_here
  StrCmp $0 "$INSTDIR" install_here
  MessageBox MB_OK|MB_ICONSTOP "$(Sp_directory_error)" /SD IDOK
  SetErrorLevel 3
  Abort
crossed_scope:
  SetErrorLevel 12
  Abort
install_here:
  ReadRegStr $PreviousPayload SHCTX "{registration}" "BundleDirectory"
  StrCmp $UpdateFrom "" extract
  StrCmp $PreviousPayload "$INSTDIR\$UpdateFrom" extract update_failed
extract:
  StrCmp $PreviousPayload "$INSTDIR\{payload}" verify_active
  IfFileExists "$INSTDIR\{payload}\*.*" publication_conflict
  ClearErrors
  SetOutPath "$INSTDIR\{payload}"
  File /r "{files}"
  IfErrors extraction_failed
  FileOpen $1 "$INSTDIR\{payload}\.serpens-{package_id}-{PureWindowsPath(payload).name}" w
  IfErrors extraction_failed
  FileClose $1
  ClearErrors
  ExecWait '"$INSTDIR\{payload}\runtime\python.exe" -I -B "$INSTDIR\{payload}\launch.py" --ensure-runtime' $0
  IfErrors no_runtime
  StrCmp $0 "0" runtime_ready
no_runtime:
  MessageBox MB_OK|MB_ICONSTOP "$(Sp_runtime_error)" /SD IDOK
  StrCpy $0 2
  Goto discard_payload
extraction_failed:
  MessageBox MB_OK|MB_ICONSTOP "$(Sp_extract_error)" /SD IDOK
  StrCpy $0 4
discard_payload:
  SetOutPath "$INSTDIR"
  RMDir /r "$INSTDIR\{payload}"
  RMDir "$INSTDIR\versions"
  SetErrorLevel $0
  Abort
verify_active:
  ClearErrors
  ExecWait '"$INSTDIR\{payload}\runtime\python.exe" -I -B "$INSTDIR\{payload}\launch.py" --ensure-runtime' $0
  IfErrors active_unavailable
  StrCmp $0 "0" runtime_ready
active_unavailable:
  MessageBox MB_OK|MB_ICONSTOP "$(Sp_active_error)" /SD IDOK
  SetErrorLevel 2
  Abort
runtime_ready:
  !insertmacro ReadTarget "StartMenuShortcut" 1 $OldStartTarget
  !insertmacro ReadTarget "DesktopShortcut" 0 $OldDesktopTarget
  SetOutPath "$INSTDIR"
{snapshot}
  ClearErrors
  IfFileExists "$INSTDIR\Uninstall.previous.exe" publication_blocked
  IfFileExists "$INSTDIR\Uninstall.new.exe" publication_blocked
  IfFileExists "$INSTDIR\{package_id}.previous.exe" publication_blocked
  IfFileExists "$INSTDIR\{package_id}.new.exe" publication_blocked
  IfFileExists "$INSTDIR\{package_id}.exe" 0 stage_launcher
  StrCmp $PreviousPayload "" publication_blocked
  ${{GetParent}} "$PreviousPayload" $0
  StrCmp $0 "$INSTDIR\versions" 0 publication_blocked
stage_launcher:
  ClearErrors
  File "/oname={package_id}.new.exe" "{launcher}"
  IfErrors publication_failed
  WriteUninstaller "$INSTDIR\Uninstall.new.exe"
  IfErrors publication_failed
  IfFileExists "$INSTDIR\Uninstall.exe" 0 publish_uninstaller
  Rename "$INSTDIR\Uninstall.exe" "$INSTDIR\Uninstall.previous.exe"
  IfErrors publication_failed
publish_uninstaller:
  Rename "$INSTDIR\Uninstall.new.exe" "$INSTDIR\Uninstall.exe"
  IfErrors restore_uninstaller
  IfFileExists "$INSTDIR\{package_id}.exe" 0 publish_launcher
  Rename "$INSTDIR\{package_id}.exe" "$INSTDIR\{package_id}.previous.exe"
  IfErrors remove_uninstaller
publish_launcher:
  Rename "$INSTDIR\{package_id}.new.exe" "$INSTDIR\{package_id}.exe"
  IfErrors restore_launcher
  WriteRegStr SHCTX "{registration}" "DisplayName" "{name}"
  WriteRegStr SHCTX "{registration}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr SHCTX "{registration}" "DisplayVersion" "{version}"
  WriteRegStr SHCTX "{registration}" "InstallLocation" "$INSTDIR"
  IfErrors restore_values
{display_icon}  WriteRegStr SHCTX "{registration}" "InstallScope" $Scope
  WriteRegStr SHCTX "{registration}" "InstallerLanguage" $LanguageTag
  WriteRegStr SHCTX "{registration}" "LicenseVersion" "{licenses['version'] if required else ''}"
  WriteRegStr SHCTX "{registration}" "LicenseSHA256" $Digest
  WriteRegStr SHCTX "{registration}" "InstallerTransaction" $ParentToken
  WriteRegStr SHCTX "{registration}" "LaunchRequest" ""
  IfErrors restore_values
  WriteRegStr SHCTX "{registration}" "BundleDirectory" "$INSTDIR\{payload}"
  IfErrors restore_values
  StrCmp "{integrations}" 1 register_open
  ReadRegStr $0 SHCTX "{registration}" "ManagedOpen"
  StrCmp $0 "1" 0 registered_open
register_open:
  ClearErrors
  WriteRegStr SHCTX "{registration}" "ManagedOpen" "{integrations}"
  IfErrors restore_values
  ExecWait '"$INSTDIR\{payload}\runtime\python.exe" -I -B -m serpens.windows_associations install $Scope' $0
  IfErrors restore_values
  StrCmp $0 0 0 restore_values
registered_open:
  StrCmp $Scope "currentUser" 0 skip_migration
  StrCmp $PreviousPayload "" skip_migration
  IfFileExists "$INSTDIR\{payload}\runtime\Lib\site-packages\serpens\distribution\cleanup.py" 0 skip_migration
  ExecWait '"$INSTDIR\{payload}\runtime\python.exe" -I -B -m serpens.distribution.cleanup upgrade "$PreviousPayload"' $0
skip_migration:
  Delete "$INSTDIR\{package_id}.previous.exe"
  Delete "$INSTDIR\Uninstall.previous.exe"
  ClearErrors
  !insertmacro ApplyShortcut ${{StartMenu}} "StartMenuShortcut" "$SMPROGRAMS" $OldStartTarget $StartTarget
  !insertmacro ApplyShortcut ${{Desktop}} "DesktopShortcut" "$DESKTOP" $OldDesktopTarget $DesktopTarget
  Push $PreviousPayload
  Call CleanupPayload
  Push $OldStartTarget
  Call CleanupPayload
  Push $OldDesktopTarget
  Call CleanupPayload
  Goto done
restore_values:
{rollback}
  Delete "$INSTDIR\{package_id}.exe"
restore_launcher:
  Rename "$INSTDIR\{package_id}.previous.exe" "$INSTDIR\{package_id}.exe"
remove_uninstaller:
  Delete "$INSTDIR\Uninstall.exe"
restore_uninstaller:
  Rename "$INSTDIR\Uninstall.previous.exe" "$INSTDIR\Uninstall.exe"
publication_failed:
  Delete "$INSTDIR\{package_id}.new.exe"
  Delete "$INSTDIR\Uninstall.new.exe"
publication_blocked:
  StrCmp $PreviousPayload "$INSTDIR\{payload}" +2
  RMDir /r "$INSTDIR\{payload}"
  RMDir "$INSTDIR\versions"
publication_conflict:
  MessageBox MB_OK|MB_ICONSTOP "$(Sp_register_error)" /SD IDOK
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
  ReadRegStr $0 SHCTX "{registration}" "InstallLocation"
  StrCmp $0 "$INSTDIR" 0 remove_local
  ReadRegStr $PreviousPayload SHCTX "{registration}" "BundleDirectory"
  ReadRegStr $0 SHCTX "{registration}" "ManagedOpen"
  StrCmp $0 "1" 0 removed_open
  ClearErrors
  ExecWait '"$INSTDIR\{payload}\runtime\python.exe" -I -B -m serpens.windows_associations remove $Scope' $0
  IfErrors cannot_remove
  StrCmp $0 0 removed_open
cannot_remove:
  SetErrorLevel 3
  Abort
removed_open:
  ; Cache removal is best effort. Never prevent uninstall for a locked browser cache.
  IfFileExists "$INSTDIR\{payload}\runtime\Lib\site-packages\serpens\distribution\cleanup.py" 0 skip_cache
  ExecWait '"$INSTDIR\{payload}\runtime\python.exe" -I -B -m serpens.distribution.cleanup $Scope' $0
skip_cache:
  ClearErrors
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
  DeleteRegKey SHCTX "{registration}"
remove_local:
  RMDir /r /REBOOTOK "$INSTDIR\{payload}"
  RMDir /REBOOTOK "$INSTDIR\versions"
  Delete /REBOOTOK "$INSTDIR\{package_id}.exe"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
'''


def build_installer(bundle: Path, output: Path, package_id: str, version: str, *,
                    title: str | None = None, icon: Path | None = None,
                    settings: BuildSettings = BuildSettings(), notifications=False, toolchain=None) -> Path:
    if not re.fullmatch(r"[a-z][a-z0-9-]+", package_id) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("Invalid installer name or version")
    if package_id == "uninstall" or re.fullmatch(r"con|prn|aux|nul|com[1-9]|lpt[1-9]", package_id):
        raise ValueError("Reserved Windows executable name")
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
        licenses = pages.prepare_licenses(bundle / "app", settings, version, temporary)
        from serpens.distribution.launcher import build_launcher
        payload = rf"versions\{version}-{token}"
        build_launcher(temporary, payload, bundle / "app" / icon if icon else None, toolchain)
        script.write_text(_script(bundle, target, package_id, version, payload, title=title, icon=icon,
                                  settings=settings, licenses=licenses, notifications=notifications),
                          encoding="utf-8-sig")
        subprocess.run([str(compiler), "/V2", str(script)], env=environment, check=True, timeout=settings.nsis_timeout_seconds)
        sidecar = output.with_suffix(".licenses.json")
        if licenses:
            temporary_index = temporary / sidecar.name
            temporary_index.write_text(json.dumps(licenses, indent=2) + "\n", encoding="utf-8")
            temporary_index.replace(sidecar)
        elif sidecar.exists():
            sidecar.unlink()
        target.replace(output)
    return output
