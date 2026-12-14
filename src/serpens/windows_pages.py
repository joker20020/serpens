"""Generate NSIS pages, language selection and consent checks."""

import hashlib

from serpens.installer import LANGUAGES, MESSAGES


def literal(value):
    return str(value).replace("$", "$$").replace('"', '$\\"')


def prepare_licenses(root, settings, version, directory):
    license = settings.license
    if license is None:
        return None
    digests = {}
    for tag in settings.installer.languages:
        raw, text = license.read(root, license.localized.get(tag, license.default))
        digests[tag] = hashlib.sha256(raw).hexdigest()
        if license.require_acceptance:
            # NSIS expects Unicode license data in UTF-16LE with a byte order mark.
            path = directory / f"{tag}.txt"
            path.write_bytes(b"\xff\xfe" + text.encode("utf-16-le"))
    return {"version": license.version or version, "require_acceptance": license.require_acceptance,
            "sha256": digests}


INIT_MESSAGES = ("scope", "conflict", "elevation", "consent")


def _message(options, tag, key):
    default = MESSAGES[key][int(tag == "zh-CN")]
    return literal(options.translations.get(tag, {}).get(key, default))


def init_messages(options):
    # NSIS does not refresh LangString until .onInit has returned.
    lines = []
    for tag in options.languages:
        lines.append(f'  StrCmp $LANGUAGE {LANGUAGES[tag][1]} 0 +{len(INIT_MESSAGES) + 1}')
        for key in INIT_MESSAGES:
            lines.append(f'  StrCpy $Init_{key} "{_message(options, tag, key)}"')
    return "\n".join(lines)


def language_tables(options, directory, licenses):
    order = dict.fromkeys([options.default_language, *options.languages])
    lines = ['!define MUI_LANGDLL_ALLLANGUAGES',
             '!define MUI_LANGDLL_WINDOWTITLE "Installer language / 安装语言"',
             '!define MUI_LANGDLL_INFO "Please select a language. / 请选择语言。"']
    for tag in order:
        lines.append(f'!insertmacro MUI_LANGUAGE "{LANGUAGES[tag][0]}"')
    for tag in order:
        _, number = LANGUAGES[tag]
        for key in MESSAGES:
            if key not in INIT_MESSAGES:
                lines.append(f'LangString Sp_{key} {number} "{_message(options, tag, key)}"')
        if licenses and licenses["require_acceptance"]:
            path = literal(directory / f"{tag}.txt")
            lines.append(f'LicenseLangString Sp_license {number} "{path}"')
    return "\n".join(lines)


def select_language(options, licenses):
    default = LANGUAGES[options.default_language][1]
    lines = [
        f'  StrCpy $LANGUAGE {default}',
        "  System::Call 'kernel32::GetUserDefaultUILanguage() i .r1'",
    ]
    for tag in options.languages:
        number = LANGUAGES[tag][1]
        lines.extend([f'  StrCmp $1 "{number}" 0 +2', f'  StrCpy $LANGUAGE {number}'])
    lines.extend([
        '  ReadRegStr $1 HKCU "$REG" "InstallerLanguage"',
        '  StrCmp $1 "" 0 +2',
        '  ReadRegStr $1 HKLM "$REG" "InstallerLanguage"',
    ])
    for tag in options.languages:
        lines.extend([f'  StrCmp $1 "{tag}" 0 +2', f'  StrCpy $LANGUAGE {LANGUAGES[tag][1]}'])
    lines.extend([
        '  ClearErrors',
        '  @GETOPTIONS "$Params" "/SERPENS-LANG=" $1',
        '  IfErrors choose_language',
    ])
    for tag in options.languages:
        lines.extend([f'  StrCmp $1 "{tag}" 0 +3', f'  StrCpy $LANGUAGE {LANGUAGES[tag][1]}',
                      '  Goto language_chosen'])
    lines.extend(['  SetErrorLevel 10', '  Quit', 'choose_language:'])
    if options.show_language_selector and len(options.languages) > 1:
        lines.extend(['  IfSilent language_chosen',
                      '  @GETOPTIONS "$Params" "/SERPENS-FROM=" $1',
                      '  IfErrors 0 language_chosen',
                      '  !insertmacro MUI_LANGDLL_DISPLAY'])
    lines.append('language_chosen:')
    for tag in options.languages:
        digest = licenses["sha256"][tag] if licenses and licenses["require_acceptance"] else ""
        lines.extend([f'  StrCmp $LANGUAGE {LANGUAGES[tag][1]} 0 +3',
                      f'  StrCpy $LanguageTag "{tag}"', f'  StrCpy $Digest "{digest}"'])
    return "\n".join(lines)


CONSENT = r'''
  ReadRegStr $1 SHCTX "$REG" "LicenseSHA256"
  StrCmp $1 $Digest consent_saved
  IfSilent 0 consent_done
  ClearErrors
  @GETOPTIONS "$Params" "/SERPENS-ACCEPT-LICENSE=" $1
  IfErrors consent_missing
  StrCmp $1 $Digest consent_done
consent_missing:
  @GETOPTIONS "$Params" "/SERPENS-FROM=" $1
  IfErrors +3
  SetSilent normal
  MessageBox MB_OK|MB_ICONSTOP "$Init_consent"
  SetErrorLevel 13
  Quit
consent_saved:
  StrCpy $AlreadyAccepted 1
consent_done:
  ClearErrors
'''

LICENSE_PAGE = r'''
Var AlreadyAccepted
!define MUI_PAGE_CUSTOMFUNCTION_PRE SkipAccepted
!define MUI_LICENSEPAGE_CHECKBOX
!insertmacro MUI_PAGE_LICENSE "$(Sp_license)"
Function SkipAccepted
  StrCmp $AlreadyAccepted 1 0 +2
  Abort
FunctionEnd
'''


def uninstaller_language(options):
    return "\n".join(
        f'  StrCmp $1 "{tag}" 0 +2\n  StrCpy $LANGUAGE {LANGUAGES[tag][1]}'
        for tag in options.languages
    )
