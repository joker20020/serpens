import ctypes
from pathlib import Path
from unittest.mock import Mock
from uuid import UUID

import pytest


APP_ID = "test-app"


@pytest.fixture
def linux_paths(monkeypatch, tmp_path):
    from serpens import paths

    home = tmp_path / "用户 home"
    home.mkdir()
    monkeypatch.setattr(paths.sys, "platform", "linux")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    for name in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        monkeypatch.delenv(name, raising=False)
    return paths.AppPaths(APP_ID), home


def test_app_paths_uses_home_defaults_without_creating_directories(linux_paths):
    paths, home = linux_paths
    expected = {
        "app-data": (paths.app_data_dir, home / ".local" / "share" / APP_ID),
        "app-config": (paths.app_config_dir, home / ".config" / APP_ID),
        "app-cache": (paths.app_cache_dir, home / ".cache" / APP_ID),
        "desktop": (paths.desktop_dir, home / "Desktop"),
        "documents": (paths.document_dir, home / "Documents"),
        "downloads": (paths.download_dir, home / "Downloads"),
        "music": (paths.audio_dir, home / "Music"),
        "videos": (paths.video_dir, home / "Videos"),
    }
    for directory, (resolve, target) in expected.items():
        assert paths.resolve(directory) == resolve() == target
        assert not target.exists()
    assert list(home.iterdir()) == []


def test_linux_accepts_absolute_xdg_homes_and_ignores_relative_overrides(monkeypatch, linux_paths, tmp_path):
    paths, home = linux_paths
    data = tmp_path / "数据 files"
    cache = tmp_path / "缓存"
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    monkeypatch.setenv("XDG_CONFIG_HOME", "relative/config")
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    assert paths.app_data_dir() == data / APP_ID
    assert paths.app_config_dir() == home / ".config" / APP_ID
    assert paths.app_cache_dir() == cache / APP_ID
    assert not data.exists() and not cache.exists()


def test_linux_personal_paths_read_xdg_config_as_data(monkeypatch, linux_paths, tmp_path):
    paths, home = linux_paths
    settings = tmp_path / "XDG 设置"
    settings.mkdir()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(settings))
    outside = tmp_path / "外部 目录"
    (settings / "user-dirs.dirs").write_text(
        '# desktop settings\n'
        'XDG_DESKTOP_DIR = "$HOME/桌面 # 入口" # desktop\n'
        f'XDG_DOCUMENTS_DIR="{outside.as_posix()}"\n'
        'XDG_DOWNLOAD_DIR="$HOME/$(unexpected-command)"\n'
        'XDG_MUSIC_DIR="$HOME/私有 音乐"\n'
        f'XDG_VIDEOS_DIR="{(outside / "影片").as_posix()}"\n',
        encoding="utf-8",
    )
    assert paths.app_config_dir() == settings / APP_ID
    assert paths.desktop_dir() == home / "桌面 # 入口"
    assert paths.document_dir() == outside
    assert paths.download_dir() == home / "$(unexpected-command)"
    assert paths.audio_dir() == home / "私有 音乐"
    assert paths.video_dir() == outside / "影片"
    assert not outside.exists()


@pytest.mark.parametrize("value", ["$HOME", "$HOME/", "$HOME/临时/..", None])
def test_linux_does_not_return_home_for_a_disabled_personal_dir(linux_paths, value):
    paths, home = linux_paths
    config = home / ".config"
    config.mkdir()
    value = home.as_posix() if value is None else value
    (config / "user-dirs.dirs").write_text(f'XDG_DOWNLOAD_DIR="{value}"\n', encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="downloads"):
        paths.download_dir()
    assert paths.document_dir() == home / "Documents"


def test_linux_invalid_personal_paths_fall_back_while_escapes_are_literal(linux_paths):
    paths, home = linux_paths
    config = home / ".config"
    config.mkdir()
    (config / "user-dirs.dirs").write_text(
        'XDG_DESKTOP_DIR="$OTHER/desktop"\n'
        'XDG_DOCUMENTS_DIR="relative/path"\n'
        r'XDG_DOWNLOAD_DIR="$HOME/\$saved \"items\""' + "\n",
        encoding="utf-8",
    )
    assert paths.desktop_dir() == home / "Desktop"
    assert paths.document_dir() == home / "Documents"
    assert paths.download_dir() == home / '$saved "items"'


def test_linux_preserves_the_configured_path_without_resolving_its_target(linux_paths):
    paths, home = linux_paths
    config = home / ".config"
    config.mkdir()
    (config / "user-dirs.dirs").write_text(
        'XDG_DOCUMENTS_DIR="$HOME/redirect/../项目\u2028文档"\n', encoding="utf-8",
    )
    assert paths.document_dir() == home / "redirect" / ".." / "项目\u2028文档"


def test_linux_relative_home_is_never_returned_as_a_current_directory(monkeypatch, linux_paths, tmp_path):
    paths, _ = linux_paths
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: Path("relative-home")))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert paths.app_config_dir() == tmp_path / APP_ID
    with pytest.raises(FileNotFoundError, match="absolute"):
        paths.app_data_dir()


@pytest.mark.parametrize("app_id", ["a", "Uppercase", "../escape", r"x\escape", None])
def test_app_id_matches_the_project_manifest_rules(app_id):
    from serpens.paths import AppPaths

    with pytest.raises(ValueError, match="app.id"):
        AppPaths(app_id)


@pytest.mark.parametrize("name", ["app_data", "Downloads", "../desktop", None, []])
def test_unknown_alias_is_rejected_before_os_lookup(monkeypatch, name):
    from serpens import paths

    monkeypatch.setattr(paths.sys, "platform", "unavailable")
    with pytest.raises(ValueError, match="directory"):
        paths.AppPaths(APP_ID).resolve(name)


def test_windows_uses_current_known_folders_instead_of_environment(monkeypatch, tmp_path):
    from serpens import paths

    targets = {
        "3eb685db-65f9-4cf6-a03a-e3ef65729f3d": tmp_path / "redirected roaming",
        "f1b32785-6fba-4fcf-9d55-7b8e7f157091": tmp_path / "local",
        "b4bfcc3a-db2c-424c-b029-7fe99a87c641": tmp_path / "OneDrive" / "新桌面",
        "fdd39ad0-238f-46af-adb4-6c85480369c7": tmp_path / "重定向的文件",
        "374de290-123f-4565-9164-39c4925e467b": tmp_path / "我的下载",
        "4bd8d571-6d19-48d3-be97-422220080e43": tmp_path / "我的音乐",
        "18989b1d-99b5-455b-841c-ab7c74e4ddfc": tmp_path / "重定向的视频",
    }
    monkeypatch.setattr(paths.sys, "platform", "win32")
    monkeypatch.setattr(paths, "_windows_known_folder", lambda folder: targets[str(folder).lower()])
    monkeypatch.setenv("APPDATA", str(tmp_path / "wrong-roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "wrong-local"))
    resolved = paths.AppPaths(APP_ID)

    assert resolved.app_data_dir() == resolved.app_config_dir() == tmp_path / "redirected roaming" / APP_ID
    assert resolved.app_cache_dir() == tmp_path / "local" / APP_ID / "cache"
    assert resolved.desktop_dir() == tmp_path / "OneDrive" / "新桌面"
    assert resolved.document_dir() == tmp_path / "重定向的文件"
    assert resolved.download_dir() == tmp_path / "我的下载"
    assert resolved.audio_dir() == tmp_path / "我的音乐"
    assert resolved.video_dir() == tmp_path / "重定向的视频"
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(("com_status", "folder_status", "error_type"), [
    (0, 0, None),
    (1, 0, None),
    (-2147417850, 0, None),
    (0, -2147467259, OSError),
    (0, -2147024891, OSError),
    (0, -2147024894, FileNotFoundError),
    (0, -2147024893, FileNotFoundError),
])
def test_windows_known_folder_wraps_native_memory_and_com(monkeypatch, tmp_path, com_status, folder_status, error_type):
    from serpens import paths

    redirected = tmp_path / "共享 目录"
    buffer = ctypes.create_unicode_buffer(str(redirected))
    identifier = "374de290-123f-4565-9164-39c4925e467b"
    calls = []

    def get_folder(guid, flags, token, output):
        assert ctypes.string_at(guid, 16) == UUID(identifier).bytes_le
        assert flags == 0x4000 and token is None
        ctypes.cast(output, ctypes.POINTER(ctypes.c_void_p))[0] = ctypes.addressof(buffer)
        calls.append("query")
        return folder_status

    def free(address):
        assert address.value == ctypes.addressof(buffer)
        calls.append("free")

    initialize = Mock(return_value=com_status)
    uninitialize = Mock(side_effect=lambda: calls.append("uninitialize"))
    monkeypatch.setattr(paths, "_windows_bindings", lambda: (get_folder, initialize, uninitialize, free))

    if error_type is None:
        assert paths._windows_known_folder(identifier) == redirected
    else:
        with pytest.raises(error_type, match=f"HRESULT 0x{folder_status & 0xffffffff:08X}") as error:
            paths._windows_known_folder(identifier)
        assert type(error.value) is error_type
    initialize.assert_called_once_with(None, 2)
    assert calls == (["query", "free"] if com_status < 0 else ["query", "free", "uninitialize"])
