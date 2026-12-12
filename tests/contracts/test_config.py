from pathlib import Path

import pytest

from serpens.config import ProjectConfig
from serpens.ipc.authority import Authority, Peer


def test_project_loads_default_windows_and_rejects_escaping_paths(tmp_path: Path):
    config = ProjectConfig.load(tmp_path)
    assert config.mode == "brownfield"
    assert config.windows == ("main", "settings")
    assert config.title is None
    assert config.window_title("main") == "Serpens · main"
    assert config.windows_icon is None and config.linux_icon is None
    assert config.minimize_to_tray is False
    (tmp_path / "serpens.toml").write_text(
        '[security.ipc]\nmode = "isolation"\nisolation_dir = "../elsewhere"\n', encoding="utf-8"
    )
    with pytest.raises(ValueError, match="isolation_dir"):
        ProjectConfig.load(tmp_path)


@pytest.mark.parametrize(("value", "expected"), [("true", True), ("false", False)])
def test_windows_minimize_to_tray_config(tmp_path, value, expected):
    (tmp_path / "serpens.toml").write_text(f"[app]\nminimize_to_tray = {value}\n", encoding="utf-8")
    assert ProjectConfig.load(tmp_path).minimize_to_tray is expected


@pytest.mark.parametrize("value", ["1", '"true"', "[]"])
def test_minimize_to_tray_requires_a_boolean(tmp_path, value):
    (tmp_path / "serpens.toml").write_text(f"[app]\nminimize_to_tray = {value}\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"app\.minimize_to_tray"):
        ProjectConfig.load(tmp_path)


def test_project_loads_title_and_platform_icons(tmp_path: Path):
    (tmp_path / "branding").mkdir()
    windows_icon = tmp_path / "branding" / "图标.ico"
    linux_icon = windows_icon.with_suffix(".png")
    for icon in (windows_icon, linux_icon):
        icon.touch()
    (tmp_path / "serpens.toml").write_text(
        '[app]\ntitle = "标记文件"\n[app.icon]\nwindows = "branding/图标.ico"\nlinux = "branding/图标.png"\n',
        encoding="utf-8",
    )
    config = ProjectConfig.load(tmp_path)
    assert config.window_title("main") == config.title == "标记文件"
    assert config.window_title("settings") == "标记文件"
    assert config.windows_icon == windows_icon
    assert config.linux_icon == linux_icon


@pytest.mark.parametrize(("settings", "invalid_key"), [
    ('title = "  "', "app.title"),
    ('title = "bad\\nline"', "app.title"),
    ('icon = "icon.ico"', "app.icon"),
    ('[app.icon]\nwindows = "../icon.ico"', "app.icon.windows"),
    ('[app.icon]\nwindows = "wrong.png"', "app.icon.windows"),
    ('[app.icon]\nlinux = "missing.png"', "app.icon.linux"),
    ('[app.icon]\nother = "icon.ico"', "app.icon"),
])
def test_invalid_title_and_icons_fail_at_config_load(tmp_path, settings, invalid_key):
    (tmp_path / "serpens.toml").write_text(f"[app]\n{settings}\n", encoding="utf-8")
    with pytest.raises(ValueError, match=invalid_key.replace(".", r"\.")):
        ProjectConfig.load(tmp_path)


def test_project_uses_nearest_uv_project_environment(tmp_path: Path):
    (tmp_path / "pyproject.toml").touch()
    project = tmp_path / "examples" / "notes"
    project.mkdir(parents=True)
    assert ProjectConfig.load(project).environment() == tmp_path / ".venv"
    (project / "pyproject.toml").touch()
    assert ProjectConfig.load(project).environment() == project / ".venv"


def test_compiles_permission_groups_and_reports_unknown_permissions():
    base = b'''
[permission_sets]
reader = ["notes:read"]
[[capabilities]]
windows = ["main"]
platforms = ["windows"]
origin = "app"
[[capabilities.grants]]
permission = "reader"
allow = ["personal"]
'''
    parsed = Authority.parse(base, permissions={"notes:read"}, windows={"main"})
    assert parsed.allows(Peer("main", "windows", "app"), "notes:read", "personal")
    with pytest.raises(ValueError, match="Unknown permission"):
        Authority.parse(base.replace(b"notes:read", b"notes:typo"), permissions={"notes:read"})
    with pytest.raises(ValueError, match="cycle"):
        Authority.parse(base.replace(b"notes:read", b"reader"), permissions={"notes:read"})
    with pytest.raises(ValueError, match="platforms"):
        Authority.parse(base.replace(b'["windows"]', b'["windwos"]'))
