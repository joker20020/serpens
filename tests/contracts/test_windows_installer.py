from pathlib import Path

from serpens.build_windows import _script


def test_windows_installer_applies_title_and_icon_to_shell_surfaces(tmp_path):
    bundle = tmp_path / "bundle"
    icon = Path("branding/mark$.ico")
    script = _script(bundle, tmp_path / "setup.exe", "tagfile", "0.3.0", "payload-test",
                     title='Tagfile $ "标签"', icon=icon)
    build_icon = bundle / "app" / "branding" / "mark$$.ico"
    installed_icon = r"$INSTDIR\payload-test\app\branding\mark$$.ico"
    assert f'\nIcon "{build_icon}"\nUninstallIcon "{build_icon}"\n' in script
    assert r'Name "Tagfile $$ $\"标签$\" 0.3.0"' in script
    assert r'"DisplayName" "Tagfile $$ $\"标签$\""' in script
    assert rf'"DisplayIcon" "$\"{installed_icon}$\",0"' in script
    shortcut = next(line for line in script.splitlines() if "CreateShortCut" in line)
    assert shortcut.endswith(f' "{installed_icon}" 0')


def test_unbranded_windows_installer_clears_old_display_icon(tmp_path):
    script = _script(tmp_path / "bundle", tmp_path / "setup.exe", "tagfile", "0.3.0", "payload-test")
    assert '\nIcon ' not in script and '\nUninstallIcon ' not in script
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
