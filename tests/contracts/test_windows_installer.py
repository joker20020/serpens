import os
from pathlib import Path

import pytest

from serpens.build_windows import _script, build_installer


def test_windows_installer_applies_title_and_icon_to_shell_surfaces(tmp_path):
    bundle = tmp_path / "bundle"
    icon = Path("branding/mark$.ico")
    script = _script(bundle, tmp_path / "setup.exe", "tagfile", "0.3.0", "payload-test",
                     title='Tagfile $ "标签"', icon=icon)
    build_icon = bundle / "app" / "branding" / "mark$$.ico"
    installed_icon = r"$INSTDIR\payload-test\app\branding\mark$$.ico"
    assert f'!define MUI_ICON "{build_icon}"' in script
    assert f'!define MUI_UNICON "{build_icon}"' in script
    assert r'Name "Tagfile $$ $\"标签$\" 0.3.0"' in script
    assert r'"DisplayName" "Tagfile $$ $\"标签$\""' in script
    assert rf'"DisplayIcon" "$\"{installed_icon}$\",0"' in script
    shortcut = next(line for line in script.splitlines() if "CreateShortCut" in line)
    assert shortcut.endswith(f' "{installed_icon}" 0')


def test_unbranded_windows_installer_clears_old_display_icon(tmp_path):
    script = _script(tmp_path / "bundle", tmp_path / "setup.exe", "tagfile", "0.3.0", "payload-test")
    assert '!define MUI_ICON' not in script and '!define MUI_UNICON' not in script
    assert 'Name "tagfile 0.3.0"' in script
    assert 'DeleteRegValue HKCU ' in script and '"DisplayIcon"' in script


def test_windows_installer_ensures_runtime_before_publishing_and_on_repair(tmp_path):
    script = _script(tmp_path / "bundle", tmp_path / "setup.exe", "tagfile", "0.3.0", "payload-test")
    extract, remaining = script.split("verify_active:", 1)
    repair, publish = remaining.split("runtime_ready:", 1)
    assert "--ensure-runtime" in extract and "--ensure-runtime" in repair
    assert "--check-runtime" not in script
    assert "Goto discard_payload" in extract
    assert "discard_payload" not in repair
    assert "WriteUninstaller" in publish


def test_update_wait_uses_project_timeout(tmp_path):
    from serpens.config import BuildSettings

    script = _script(tmp_path, tmp_path / "setup.exe", "demo", "1.0.0", "payload-test",
                     settings=BuildSettings.load({"update_exit_timeout_ms": 42000}))
    assert "WaitForSingleObject(p r2, i 42000)" in script


def test_windows_installer_exposes_optional_shortcuts_and_finish_launch(tmp_path):
    script = _script(tmp_path, tmp_path / "setup.exe", "demo", "1.0.0", "payload-test")
    assert '!include "MUI2.nsh"' in script
    assert '!insertmacro MUI_PAGE_FINISH' in script
    assert '!define MUI_FINISHPAGE_RUN_FUNCTION LaunchApp' in script
    assert 'Section "Start menu shortcut"' in script
    assert 'Section /o "Desktop shortcut"' in script
    for folder in ("$SMPROGRAMS", "$DESKTOP"):
        assert f'Delete "{folder}\\demo.lnk"' in script


def test_optional_shortcut_errors_do_not_abort_payload_publication(tmp_path):
    script = _script(tmp_path, tmp_path / "setup.exe", "demo", "1.0.0", "payload-test")
    apply = script.split("!macro ApplyShortcut ", 1)[1].split("!macroend", 1)[0]
    assert "publication_failed" not in apply
    publish = script.split("runtime_ready:", 1)[1].split("publication_failed:", 1)[0]
    assert publish.index('"BundleDirectory"') < publish.index("!insertmacro ApplyShortcut")
    cleanup = script.split("!macro DefineCleanup ", 1)[1].split("!macroend", 1)[0]
    for target in ("$StartTarget", "$DesktopTarget"):
        assert f"StrCmp $2 {target} finished" in cleanup
    assert publish.index("!insertmacro ApplyShortcut") < publish.index("Call CleanupPayload")


@pytest.mark.skipif(os.name != "nt" or not os.getenv("SERPENS_MAKENSIS"),
                    reason="Real Windows installer build requires SERPENS_MAKENSIS")
def test_windows_modern_installer_compiles_with_real_nsis(tmp_path):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "manifest.json").write_text("{}")
    installer = build_installer(bundle, tmp_path / "setup.exe", "demo", "1.0.0",
                                title='Demo $ "标签"')
    with installer.open("rb") as binary:
        assert binary.read(2) == b"MZ"
