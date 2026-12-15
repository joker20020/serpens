"""Win32 window state, WebView2 visibility and optional desktop pixel checks."""

import ctypes as c
from ctypes import wintypes as w
import os

import pytest

from serpens.__main__ import load_app
from serpens.config import ProjectConfig
from serpens.plugins import prepare_plugins
from serpens.scaffold import create_project


@pytest.fixture
def desktop(native_windows, tmp_path):
    native = native_windows
    root = create_project(tmp_path / "render", template="vanilla", desktop_only=False,
                          framework_wheel=None, npm_cli=None) / "src-serpens"
    project = root / "serpens.toml"
    project.write_text(project.read_text(encoding="utf-8").replace(
        'windows = ["main"]', 'windows = ["main", "popup"]\ndecorations = false\nminimize_to_tray = true') + """
[app.tray]
menu_window = "popup"
menu_width = 224
menu_height = 124
""", encoding="utf-8")
    with (root / "capabilities.toml").open("a", encoding="utf-8") as file:
        file.write("""
[[capabilities.grants]]
permission = "serpens:window-manage"
allow = ["set-resizable"]
[[capabilities]]
windows = ["popup"]
platforms = ["windows"]
origin = "app"
[[capabilities.grants]]
permission = "serpens:tray-action"
allow = ["dismiss", "open"]
""")
    config = ProjectConfig.load(root, mode=native.mode)
    app = load_app(config)
    plan = prepare_plugins(config, app, platform="windows")
    with plan.activate(app) as plugins:
        host = native.make_host(root, tmp_path / "profile", native.mode, commands=app.commands,
                                topics=app.topics, plugins=plugins, visible=True)
        with native.running(host):
            yield host


def mark_page(window):
    window.evaluate("""(() => {
        const marker = document.createElement('div')
        marker.style.cssText = 'position:fixed;inset:0;background:#183048;z-index:2147483647'
        document.body.append(marker)
    })()""")


def assert_painted(window, top=False):
    if os.getenv("SERPENS_TEST_WINDOW_PIXELS") != "1":
        return
    from serpens.host import win32
    get_dc = win32.api(win32.user, "GetDC", w.HDC, w.HWND)
    release_dc = win32.api(win32.user, "ReleaseDC", c.c_int, w.HWND, w.HDC)
    pixel = win32.api(c.WinDLL("gdi32"), "GetPixel", w.DWORD, w.HDC, c.c_int, c.c_int)

    samples = []

    def painted():
        rect = window.desktop.bounds()
        x = (rect.left + rect.right) // 2
        rows = range(rect.top + 1, rect.top + 13) if top else [(rect.top + rect.bottom) // 2]
        dc = get_dc(None)
        try:
            samples[:] = [pixel(dc, x, row) for row in rows]
            return all(color == 0x483018 for color in samples)
        finally:
            release_dc(None, dc)

    try:
        window.app.wait(painted, "desktop pixels matching the WebView marker", timeout=5)
    except TimeoutError:
        target = win32.api(win32.user, "WindowFromPoint", w.HWND, w.POINT)
        rect = window.desktop.bounds()
        point = w.POINT((rect.left + rect.right) // 2, rect.top + 1 if top else (rect.top + rect.bottom) // 2)
        covered = win32.get_ancestor(target(point), 2) != window.hwnd
        pytest.fail(f"Expected 0x483018, got {[hex(color) for color in samples]}, occluded={covered}")


def assert_visibility(window, visible):
    from serpens.host import win32
    window.app.wait(lambda: bool(win32.is_visible(window.hwnd)) == visible, "HWND visibility")
    assert bool(win32.output(window.controller, 3, w.BOOL)) == visible
    state = "visible" if visible else "hidden"
    window.app.wait(lambda: window.evaluate("document.visibilityState") == state, state, timeout=5)


def test_tray_webview_visibility(desktop, monkeypatch):
    from serpens.host import win32, win32_tray as shell
    monkeypatch.setattr(shell, "notify_icon", lambda *_: True)
    main, popup = desktop.windows["main"], desktop.windows["popup"]
    assert_visibility(popup, False)
    mark_page(popup)
    popup.evaluate("""window.addEventListener('keydown', e => {
        if (e.key === 'Escape') window.serpens.invoke('serpens.tray.action', {action:'dismiss'})
    })""")
    main.control("minimize", None)
    assert_visibility(main, False)
    for reason in ("blur", "escape", "open"):
        win32.send_message(main.hwnd, shell.TRAY_CALLBACK, (200 << 16) | 200,
                           (shell.ICON_ID << 16) | shell.WM_CONTEXTMENU)
        assert_visibility(popup, True)
        assert_painted(popup)
        if reason == "blur":
            popup.menu_focused = True
            with monkeypatch.context() as mock:
                mock.setattr(win32, "foreground_window", lambda: main.hwnd)
                popup.update_bounds()
        elif reason == "escape":
            popup.evaluate("window.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape'}))")
        else:
            assert popup.run("await window.serpens.invoke('serpens.tray.action', {action:'open'})")
        assert_visibility(popup, False)
    assert_visibility(main, True)


def check_resize_commands(window, xs, ys):
    from serpens.host import win32, win32_tray as shell

    # Stop at SC_SIZE so the test cannot enter an interactive drag loop.
    commands = []

    @shell._SUBCLASS
    def intercept(hwnd, message, wp, lp, *_):
        if message == shell.WM_SYSCOMMAND and wp & 0xfff0 == 0xf000:
            commands.append(wp & 0xf)
            return 0
        return shell._default_subclass(hwnd, message, wp, lp)

    border = window.desktop.border.hwnd
    assert border and win32.is_visible(border)
    if os.getenv("SERPENS_TEST_WINDOW_PIXELS") == "1":
        # Directly messaging the host alone cannot catch WebView2 stealing input.
        target = win32.api(win32.user, "WindowFromPoint", w.HWND, w.POINT)
        assert target(w.POINT(xs[1], ys[0])) in (border, window.hwnd)
        assert target(w.POINT(xs[0], ys[1])) in (border, window.hwnd)
        assert target(w.POINT(xs[1], ys[1])) != border
    assert shell._set_subclass(window.hwnd, intercept, 12, 0)
    try:
        for y in ys:
            for x in xs:
                if x == xs[1] and y == ys[1]:
                    continue
                point = (x & 0xffff) | ((y & 0xffff) << 16)
                hit = win32.send_message(border, 0x84, 0, point)
                win32.send_message(border, 0xa1, hit, point)
        assert commands == [4, 3, 5, 1, 2, 7, 6, 8]
    finally:
        shell._remove_subclass(window.hwnd, intercept, 12)


def place_for_pixel_check(window):
    """Choose a visible patch of the desktop without moving other applications."""
    from serpens.host import win32

    target = win32.api(win32.user, "WindowFromPoint", w.HWND, w.POINT)
    work = window.desktop.control("current-monitor", None)["workArea"]
    width = min(800, work["size"]["width"])
    height = min(600, work["size"]["height"])
    for fx, fy in ((0.5, 0.5), (0, 0), (1, 1), (1, 0), (0, 1)):
        x = work["position"]["x"] + round((work["size"]["width"] - width) * fx)
        y = work["position"]["y"] + round((work["size"]["height"] - height) * fy)
        assert win32.set_window_pos(window.hwnd, -1, x, y, width, height, 0)
        window.control("set-focus", None)
        window.app.wait(lambda: window.position == (x, y), "test window placement")
        points = [(width // 2, 1), (width // 2, 12), (1, height // 2), (width // 2, height // 2)]
        def unobstructed():
            return all(win32.get_ancestor(target(w.POINT(x + dx, y + dy)), 2) == window.hwnd
                       for dx, dy in points)
        try:
            window.app.wait(unobstructed, "test area unobstructed", timeout=0.5)
        except TimeoutError:
            continue
        return
    pytest.fail("No unobstructed area for the window pixel test")


def test_frameless_resizing(desktop):
    from serpens.host import win32
    window = desktop.windows["main"]
    hwnd = window.hwnd
    if os.getenv("SERPENS_TEST_WINDOW_PIXELS") == "1":
        place_for_pixel_check(window)
    mark_page(window)

    def resize(enable):
        assert window.run("""await window.serpens.invoke('serpens.window.manage', {
            operation:'set-resizable', instance:'', value:{data:%s}})""" % str(enable).lower())

    def bounds(inner=False):
        r = window.desktop.bounds(inner)
        return r.left, r.top, r.right, r.bottom

    def hit(x, y):
        return win32.send_message(hwnd, 0x84, 0, (x & 0xffff) | ((y & 0xffff) << 16))

    normal = bounds()
    for enabled in (True, False, True):
        resize(enabled)
        assert bounds(True) == bounds() == normal
        left, top, right, bottom = normal
        xs = (left + 1, (left + right) // 2, right - 2)
        ys = (top + 1, (top + bottom) // 2, bottom - 2)
        assert [hit(x, y) for y in ys for x in xs] == (
            [13, 12, 14, 10, 1, 11, 16, 15, 17] if enabled else [1] * 9)
        assert_painted(window, top=True)
        if enabled:
            check_resize_commands(window, xs, ys)
        else:
            assert window.desktop.border.hwnd is None
    work = window.desktop.control("current-monitor", None)["workArea"]
    x, y = work["position"]["x"], work["position"]["y"]
    window.control("maximize", None)
    desktop.wait(lambda: window.desktop.border.hwnd is None, "no resize border when maximized")
    assert bounds(True) == (x, y, x + work["size"]["width"], y + work["size"]["height"])
    assert hit(x + 1, y + 1) == 1
    window.control("unmaximize", None)
    desktop.wait(lambda: window.desktop.border.hwnd, "restored resize border")
    assert bounds(True) == bounds() == normal
    window.control("set-decorations", True)
    desktop.wait(lambda: window.desktop.border.hwnd is None, "native frame restored")
    assert bounds(True)[1] > bounds()[1]
