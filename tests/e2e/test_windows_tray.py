import shutil

from test_bridge import EXAMPLE, make_app


def _create_app(native, tmp_path, enabled):
    example = shutil.copytree(EXAMPLE, tmp_path / "notes")
    config = example / "serpens.toml"
    base = config.read_text(encoding="utf-8")
    config.write_text(base.replace("[app]", f"[app]\nminimize_to_tray = {str(enabled).lower()}", 1), encoding="utf-8")
    return make_app(native, example, tmp_path / "profile", native.mode, visible=True)


def test_windows_tray_custom_action(native_windows, tmp_path, monkeypatch):
    from serpens.host import win32, win32_tray as tray

    calls = []
    app = _create_app(native_windows, tmp_path, True)
    app.tray_items["sync"] = ("Sync", lambda window, handle: calls.append(window.label))
    monkeypatch.setattr(tray, "notify_icon", lambda *_: True)
    monkeypatch.setattr(tray, "track_popup_menu", lambda *args: 2)
    with native_windows.running(app):
        main = app.windows["main"]
        assert [label for label, _ in main.tray.menu] == ["Open", "Sync", "Exit"]
        win32.send_message(main.hwnd, tray.WM_SYSCOMMAND, tray.SC_MINIMIZE, 0)
        win32.send_message(main.hwnd, tray.TRAY_CALLBACK, 0, (tray.ICON_ID << 16) | tray.WM_CONTEXTMENU)
        assert calls == ["main"]
        assert main.tray.hidden and not app.quit_requested.is_set()


def test_windows_tray_preserves_renderer_and_exits_through_host(native_windows, tmp_path, monkeypatch):
    from ctypes import wintypes
    from serpens.host import win32, win32_tray as tray

    show_state = win32.api(win32.user, "IsWindowVisible", wintypes.BOOL, wintypes.HWND)
    is_iconic = win32.api(win32.user, "IsIconic", wintypes.BOOL, wintypes.HWND)
    active = set()
    calls = []

    def notify(command, data):
        entry = data._obj
        if command == tray.NIM_ADD:
            active.add(entry.hwnd)
        elif command == tray.NIM_DELETE:
            active.discard(entry.hwnd)
        calls.append((entry.hwnd, command))
        return True

    monkeypatch.setattr(tray, "notify_icon", notify)
    with native_windows.running(_create_app(native_windows, tmp_path, True)) as host:
        main, settings = host.windows["main"], host.windows["settings"]
        session = main.session.id
        assert show_state(main.hwnd) and show_state(settings.hwnd)

        win32.send_message(settings.hwnd, 0x0112, 0xF020, 0)  # WM_SYSCOMMAND / SC_MINIMIZE
        assert is_iconic(settings.hwnd) and not active
        win32.send_message(main.hwnd, 0x0112, 0xF020, 0)
        assert main.alive and not show_state(main.hwnd)
        assert active == {main.hwnd}
        assert main.run("await window.test.read('personal')") == {"title": "Plan", "body": "Friday"}
        assert main.session.id == session

        taskbar_created = tray.register_message("TaskbarCreated")
        active.clear()  # Model a fresh notification area without restarting Explorer.
        win32.send_message(main.hwnd, taskbar_created, 0, 0)
        assert active == {main.hwnd}
        win32.send_message(main.hwnd, tray.TRAY_CALLBACK, 0, (tray.ICON_ID << 16) | tray.NIN_SELECT)
        assert show_state(main.hwnd) and not is_iconic(main.hwnd)
        assert not active

        win32.send_message(main.hwnd, 0x0112, 0xF020, 0)
        monkeypatch.setattr(tray, "track_popup_menu", lambda *args: tray.MENU_OPEN)
        win32.send_message(main.hwnd, tray.TRAY_CALLBACK, 0, (tray.ICON_ID << 16) | tray.WM_CONTEXTMENU)
        assert show_state(main.hwnd) and not active

        win32.send_message(main.hwnd, 0x0112, 0xF020, 0)
        monkeypatch.setattr(tray, "track_popup_menu", lambda *args: tray.MENU_EXIT)
        win32.send_message(main.hwnd, tray.TRAY_CALLBACK, 0, (tray.ICON_ID << 16) | tray.WM_CONTEXTMENU)
        assert host.quit_requested.is_set()
        host.serve()
    assert not active
    assert calls[-1] == (main.hwnd, tray.NIM_DELETE)
    assert not main.alive and not settings.alive


def test_windows_tray_falls_back_when_shell_registration_fails(native_windows, tmp_path, monkeypatch):
    from ctypes import wintypes
    from unittest.mock import Mock
    from serpens.host import win32, win32_tray as tray

    is_iconic = win32.api(win32.user, "IsIconic", wintypes.BOOL, wintypes.HWND)
    is_visible = win32.api(win32.user, "IsWindowVisible", wintypes.BOOL, wintypes.HWND)
    notify = Mock(return_value=False)
    monkeypatch.setattr(tray, "notify_icon", notify)
    with native_windows.running(_create_app(native_windows, tmp_path, True)) as host:
        primary = host.windows["main"]
        win32.send_message(primary.hwnd, 0x0112, 0xF020, 0)
        assert is_iconic(primary.hwnd) and is_visible(primary.hwnd)
        notify.assert_called_once()
        assert notify.call_args.args[0] == tray.NIM_ADD
