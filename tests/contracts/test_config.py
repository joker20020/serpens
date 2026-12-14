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


@pytest.mark.parametrize("option", [
    'app_host = "https://web.invalid"', 'app_host = "web.invalid:8000"',
    'sdk_host = "remote.example.com"', 'app_host = "sdk.serpens.invalid"',
    'app_host = "bad..invalid"', 'app_host = "web.invalid/path"',
    'isolation_host = 3', 'unknown_host = "demo.invalid"',
])
def test_webview_origins_reject_invalid_or_shared_hosts(tmp_path, option):
    (tmp_path / "serpens.toml").write_text(f"[security.origins]\n{option}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="security.origins"):
        ProjectConfig.load(tmp_path)


@pytest.mark.parametrize("option", ["width = true", "height = -1", "width = 0", "startup_timeout_ms = 0"])
def test_invalid_window_options(tmp_path, option):
    (tmp_path / "serpens.toml").write_text(f"[app]\n{option}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="app"):
        ProjectConfig.load(tmp_path)


@pytest.mark.parametrize("settings", [
    "[runtime]\nworkers = 0", "[runtime]\ncapacity = true", "[runtime]\ntypo = 1",
    "[build]\nfrontend_dist = '../outside'", "[build]\noutput_dir = '.'",
    "[build]\ncategory = 'Utility;Other'", '[build]\nmaintainer = "Developer\\nDepends: malicious"',
    "[build]\nnsis_timeout_seconds = -2", "[webview2]\ninstall_timeout_seconds = 0",
])
def test_invalid_runtime_and_build_settings_are_rejected(tmp_path, settings):
    (tmp_path / "serpens.toml").write_text(settings, encoding="utf-8")
    with pytest.raises(ValueError, match="runtime|build|webview2"):
        ProjectConfig.load(tmp_path)


def test_runtime_settings_reach_the_session_and_scaffold(tmp_path):
    from serpens.app import UiQueue
    from serpens.ipc.protocol import Session
    from serpens.runtime import Runtime
    from serpens.scaffold import create_project

    desktop = create_project(tmp_path / "sample", template="vanilla", desktop_only=False,
                             framework_wheel=None, npm_cli=None) / "src-serpens"
    with (desktop / "serpens.toml").open("a", encoding="utf-8") as file:
        file.write("""
[runtime]
workers = 1
capacity = 2
ui_queue_capacity = 1
max_resources = 1
max_page_size = 1
request_timeout_ms = 7111
startup_notice_ms = 12222
[build]
frontend_dist = "web/out"
output_dir = "out"
[security.origins]
sdk_host = "assets.example.invalid"
""")
    project = ProjectConfig.load(desktop)
    assert project.frontend_settings()["frontendDist"] == "web/out"
    assert project.frontend_settings()["outputDir"] == "out"
    assert project.needs_rendering
    for name, expected in [("bridge.js", b"7111"), ("desktop.js", b"12222"),
                           ("startup.html", b"https://assets.example.invalid/serpens.png")]:
        source = (desktop / "sdk" / name).read_bytes()
        assert b"__SERPENS_" not in source
        assert expected in project.render_asset(source, project.origins)
    queue = UiQueue(project.runtime.ui_queue_capacity)
    queue.submit(lambda: None)
    with pytest.raises(RuntimeError, match="busy"):
        queue.submit(lambda: None).result()
    queue.close()
    with Runtime(settings=project.runtime) as runtime:
        session = Session("brownfield", "main", Peer("main", "windows", "app"),
                          Authority(()), [], {}, {}, runtime)
        handle = session.resources.add([1, 2])
        with pytest.raises(RuntimeError, match="limit"):
            session.resources.add([])
        with pytest.raises(ValueError, match="page"):
            session.resources.page(handle, 0, 2)
        session.close()


def test_virtual_host_rendering_uses_exact_origins_in_one_pass():
    from serpens.origins import WebOrigins

    origins = WebOrigins.load({"sdk_host": "app.serpens.invalid", "app_host": "sdk.serpens.invalid"})
    source = b"https://sdk.serpens.invalid/desktop.js https://app.serpens.invalid/ https://app.serpens.invalid.example/"
    assert origins.render(source) == (
        b"https://app.serpens.invalid/desktop.js https://sdk.serpens.invalid/ https://app.serpens.invalid.example/"
    )


@pytest.mark.parametrize("option", [
    'menu_window = "main"', 'menu_window = "missing"', 'menu_width = 0',
    'menu_height = true', 'menu_label = ""', 'menu_window = 42',
])
def test_tray_rejects_invalid_popup(tmp_path, option):
    (tmp_path / "serpens.toml").write_text("[app]\nminimize_to_tray = true\n[app.tray]\n" + option)
    with pytest.raises(ValueError, match="app.tray"):
        ProjectConfig.load(tmp_path)


def test_sample_tray_capabilities_are_separate(tmp_path):
    from shutil import copyfile
    from serpens.scaffold import create_project

    sample = Path(__file__).parents[2] / "examples/tray-menu"
    desktop = create_project(tmp_path / "tray-demo", template="vue", desktop_only=False,
                             framework_wheel=None, npm_cli=None) / "src-serpens"
    for name in ("serpens.toml", "capabilities.toml"):
        copyfile(sample / name, desktop / name)
    config = ProjectConfig.load(desktop)
    assert config.window_geometry("popup") == (260, 168, False)
    auth = Authority.load(config.authority, windows=set(config.windows))
    for platform in ("windows", "linux", "macos"):
        popup = Peer("popup", platform, "app")
        main = Peer("main", platform, "app")
        assert auth.allows(popup, "serpens:tray-action", "open")
        assert not auth.allows(main, "serpens:tray-action", "exit")
        assert not auth.allows(popup, "app:ping", "desktop")


def test_tray_labels_actions_and_window_config(tmp_path):
    from serpens import App

    project = tmp_path / "serpens.toml"
    project.write_text('[app]\ndecorations = false\n[app.tray]\nopen_label = "Restore"\nexit_label = "Quit"')
    config = ProjectConfig.load(tmp_path)
    assert not config.decorations
    assert (config.tray.open_label, config.tray.exit_label) == ("Restore", "Quit")
    for invalid in ('[app]\ndecorations = 0', '[app.tray]\nopen_label = ""', '[app.tray]\nexit_label = 1'):
        project.write_text(invalid)
        with pytest.raises(ValueError):
            ProjectConfig.load(tmp_path)
    app = App()
    app.tray_item("sync", "Sync")(lambda *_: None)
    for item_id in ("open", "exit", "sync"):
        with pytest.raises(ValueError):
            app.tray_item(item_id, "Sync")(lambda *_: None)
    with pytest.raises(ValueError):
        app.command("other", permission="serpens:window-control", scope="action", params={"action": str})
