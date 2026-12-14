"""NSIS scope selection. The machine destination is never supplied by the caller."""

VARIABLES = """
Var Scope
Var Params
Var LanguageTag
Var Digest
Var ParentToken
Var Admin
Var Handoff
"""

SELECT = r'''
  StrCpy $Scope ""
  ClearErrors
  @GETOPTIONS "$Params" "/SERPENS-SCOPE=" $Scope
  IfErrors no_scope
  StrCmp $Scope "currentUser" no_scope
  StrCmp $Scope "perMachine" no_scope invalid_scope
no_scope:
  ReadRegStr $1 HKCU "$REG" "InstallLocation"
  ReadRegStr $2 HKLM "$REG" "InstallLocation"
  StrCmp $1 "" check_machine
  StrCmp $2 "" 0 scope_conflict
  StrCmp $Scope "perMachine" scope_conflict
  StrCpy $Scope "currentUser"
  Goto check_scope
check_machine:
  StrCmp $2 "" choose_scope
  StrCmp $Scope "currentUser" scope_conflict
  StrCpy $Scope "perMachine"
  Goto check_scope
choose_scope:
  StrCmp $Scope "" 0 check_scope
  StrCpy $Scope "@MODE"
  StrCmp $Scope "both" 0 check_scope
  IfSilent invalid_scope
  MessageBox MB_YESNOCANCEL|MB_ICONQUESTION "$Init_scope" IDYES choose_user IDNO choose_machine
  SetErrorLevel 1
  Quit
choose_user:
  StrCpy $Scope "currentUser"
  Goto check_scope
choose_machine:
  StrCpy $Scope "perMachine"
check_scope:
  StrCmp "@MODE" "both" scope_allowed
  StrCmp "@MODE" $Scope scope_allowed scope_conflict
invalid_scope:
  SetErrorLevel 11
  Quit
scope_conflict:
  MessageBox MB_OK|MB_ICONSTOP "$Init_conflict" /SD IDOK
  SetErrorLevel 12
  Quit
scope_allowed:
  UserInfo::GetAccountType
  Pop $Admin
  StrCmp $Scope "perMachine" machine
  SetShellVarContext current
  Goto scope_ready
machine:
  SetShellVarContext all
  StrCpy $INSTDIR "$PROGRAMFILES64\@ID"
  StrCmp $Admin "Admin" elevated
  IfSilent elevation_failed
  ; Preserve an updater handoff only for this machine's active payload.
  StrCpy $Handoff ""
  ClearErrors
  @GETOPTIONS "$Params" "/SERPENS-FROM=" $0
  IfErrors request_admin
  ReadRegStr $1 HKLM "$REG" "BundleDirectory"
  StrCmp $1 "$INSTDIR\$0" 0 handoff_failed
  @GETOPTIONS "$Params" "/SERPENS-PID=" $2
  IfErrors handoff_failed
  IntOp $3 $2 + 0
  StrCmp $2 $3 0 handoff_failed
  IntCmp $3 0 handoff_failed handoff_failed
  StrCpy $Handoff " /SERPENS-FROM=$0 /SERPENS-PID=$3"
  Goto request_admin
handoff_failed:
  SetErrorLevel 5
  Quit
request_admin:
  System::Call 'kernel32::GetCurrentProcessId() i .r0'
  System::Call 'kernel32::GetTickCount() i .r1'
  StrCpy $ParentToken "$0-$1"
  ClearErrors
  ExecShellWait "runas" "$EXEPATH" "/SERPENS-SCOPE=perMachine /SERPENS-LANG=$LanguageTag /SERPENS-PARENT=$ParentToken$Handoff"
  IfErrors elevation_failed
  ReadRegStr $0 HKLM "$REG" "InstallerTransaction"
  StrCmp $0 $ParentToken 0 elevation_failed
  ReadRegStr $0 HKLM "$REG" "LaunchRequest"
  StrCmp $0 $ParentToken 0 parent_done
  Call LaunchApp
parent_done:
  SetErrorLevel 0
  Quit
elevation_failed:
  MessageBox MB_OK|MB_ICONSTOP "$Init_elevation" /SD IDOK
  SetErrorLevel 14
  Quit
elevated:
  @GETOPTIONS "$Params" "/SERPENS-PARENT=" $ParentToken
scope_ready:
  ClearErrors
'''

DIRECTORY = r'''
!define MUI_PAGE_CUSTOMFUNCTION_PRE SkipMachineDirectory
!insertmacro MUI_PAGE_DIRECTORY
Function SkipMachineDirectory
  StrCmp $Scope "perMachine" 0 +2
  Abort
FunctionEnd
'''

LAUNCH = r'''
  ; Only the original standard-user process may launch an application.
  StrCmp $Admin "Admin" 0 launch
  StrCmp $ParentToken "" done
  WriteRegStr HKLM "$REG" "LaunchRequest" $ParentToken
  Goto done
launch:
  SetOutPath "$INSTDIR"
  Exec '"$INSTDIR\@PAYLOAD\runtime\pythonw.exe" -I -B "$INSTDIR\@PAYLOAD\launch.py"'
done:
'''

UNINSTALL = r'''
Function un.onInit
  SetRegView 64
  ReadRegStr $0 HKLM "$REG" "InstallLocation"
  StrCmp $0 "$INSTDIR" 0 user
  StrCmp "$INSTDIR" "$PROGRAMFILES64\@ID" 0 mismatch
  SetShellVarContext all
  StrCpy $Scope "perMachine"
  UserInfo::GetAccountType
  Pop $0
  StrCmp $0 "Admin" ready
  IfSilent denied
  ClearErrors
  ExecShellWait "runas" "$INSTDIR\Uninstall.exe"
  IfErrors denied
  Quit
denied:
  SetErrorLevel 14
  Quit
user:
  StrCpy $Scope "currentUser"
  SetShellVarContext current
  ReadRegStr $0 HKCU "$REG" "InstallLocation"
  StrCmp $0 "$INSTDIR" 0 mismatch
ready:
  ReadRegStr $0 SHCTX "$REG" "BundleDirectory"
  StrCmp $0 "$INSTDIR\@PAYLOAD" 0 mismatch
  ReadRegStr $1 SHCTX "$REG" "InstallerLanguage"
@UNLANG
  Return
mismatch:
  SetErrorLevel 12
  Quit
FunctionEnd
'''


def render(code, registration, package_id, payload, mode, unlang=""):
    return (code.replace("$REG", registration).replace("@ID", package_id)
            .replace("@PAYLOAD", payload).replace("@MODE", mode).replace("@UNLANG", unlang)
            .replace("@GETOPTIONS", "$" + "{GetOptions}"))


# Snapshot only the values published before the active payload changes.
PUBLISHED = ("DisplayName", "UninstallString", "DisplayVersion", "InstallLocation", "DisplayIcon",
             "InstallScope", "InstallerLanguage", "LicenseVersion", "LicenseSHA256",
             "InstallerTransaction", "LaunchRequest", "ManagedOpen", "BundleDirectory")


def publication(registration):
    variables, snapshot, restore = [], [], []
    for name in PUBLISHED:
        variables.append(f"Var Saved{name}")
        snapshot.append(f'  ReadRegStr $Saved{name} SHCTX "{registration}" "{name}"')
        restore.extend([f'  StrCmp $Saved{name} "" 0 +3',
                        f'  DeleteRegValue SHCTX "{registration}" "{name}"',
                        '  Goto +2',
                        f'  WriteRegStr SHCTX "{registration}" "{name}" $Saved{name}'])
    restore.append(f'  DeleteRegKey /ifempty SHCTX "{registration}"')
    return tuple("\n".join(lines) for lines in (variables, snapshot, restore))
