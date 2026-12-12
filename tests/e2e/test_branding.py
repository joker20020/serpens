import ctypes as c
from ctypes import wintypes as w
from shutil import copytree
from struct import pack

from test_bridge import EXAMPLE, make_app


def write_test_icon(path):
    sizes = (16, 32)
    offset = 6 + 16 * len(sizes)
    entries = []
    images = []
    for size in sizes:
        pixels = bytes((0xC1, 0x90, 0x15, 0xFF)) * size**2
        mask = bytes(4 * size)
        image = pack("<IiiHHIIiiII", 40, size, 2 * size, 1, 32, 0, len(pixels), 0, 0, 0, 0) + pixels + mask
        entries.append(pack("<BBBBHHII", size, size, 0, 0, 1, 32, len(image), offset))
        images.append(image)
        offset += len(image)
    path.write_bytes(pack("<HHH", 0, 1, len(sizes)) + b"".join(entries + images))


def test_win32_window_title_and_owned_icons(native_windows, tmp_path):
    from serpens.host.win32 import api, get_window_text, user

    project = copytree(EXAMPLE, tmp_path / "application")
    icon_dir = project / "品牌 资源"
    icon_dir.mkdir()
    write_test_icon(icon_dir / "测试.ico")
    title = "带图标的示例 · Serpens"
    config = project / "serpens.toml"
    content = config.read_text(encoding="utf-8").replace("[app]", f'[app]\ntitle = "{title}"')
    config.write_text(f'{content}\n[app.icon]\nwindows = "品牌 资源/测试.ico"\n', encoding="utf-8")

    send = api(user, "SendMessageW", c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    post = api(user, "PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    copy_icon = api(user, "CopyIcon", w.HICON, w.HICON)
    destroy_icon = api(user, "DestroyIcon", w.BOOL, w.HICON)
    icons_by_window = {}
    app = make_app(native_windows, project, tmp_path / "profile", native_windows.mode)
    with native_windows.running(app):
        for label, window in app.windows.items():
            displayed = c.create_unicode_buffer(100)
            get_window_text(window.hwnd, displayed, len(displayed))
            assert displayed.value == title
            icons = tuple(send(window.hwnd, 0x007F, size, 0) for size in (0, 1))  # WM_GETICON
            assert all(icons) and icons[0] != icons[1]
            icons_by_window[label] = icons

        assert post(app.windows["main"].hwnd, 0x0010, 0, 0)  # WM_CLOSE
        app.wait(lambda: "main" not in app.windows, "close branded window")
        for icon in icons_by_window["settings"]:
            duplicate = copy_icon(icon)
            assert duplicate
            assert destroy_icon(duplicate)

    for icon in set(icon for icons in icons_by_window.values() for icon in icons):
        duplicate = copy_icon(icon)
        if duplicate:
            destroy_icon(duplicate)
        assert not duplicate, "the host must release owned icon handles after closing its windows"


def test_win32_default_window_title_and_icon(native_windows, tmp_path):
    from serpens.host.win32 import api, get_window_text, user

    app = make_app(native_windows, EXAMPLE, tmp_path, native_windows.mode)
    with native_windows.running(app):
        hwnd = app.windows["main"].hwnd
        displayed = c.create_unicode_buffer(100)
        get_window_text(hwnd, displayed, len(displayed))
        assert displayed.value == "Serpens · main"
        send = api(user, "SendMessageW", c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        assert not any(send(hwnd, 0x007F, size, 0) for size in (0, 1))  # WM_GETICON
