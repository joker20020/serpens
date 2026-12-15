import sys

import pytest


@pytest.mark.skipif(sys.platform != "win32", reason="Requires Win32 DPI APIs")
@pytest.mark.parametrize("dpi", (96, 120, 144, 192))
def test_frameless_resize_thresholds_on_negative_monitor(dpi):
    from ctypes import wintypes as w
    from serpens.host.win32_frame import resize_hit, thickness

    bounds = w.RECT(-1280, -720, -100, -50)
    dx, dy = thickness(dpi)
    assert 0 < dx < 100 and 0 < dy < 100
    assert resize_hit(bounds, -1280 + dx - 1, -720 + dy - 1, dpi) == 13
    assert resize_hit(bounds, -1280 + dx, -720 + dy, dpi) == 1
    assert resize_hit(bounds, -100 - dx, -50 - dy, dpi) == 17
    assert resize_hit(bounds, -100 - dx - 1, -50 - dy - 1, dpi) == 1
    if dpi == 192:
        assert dx > thickness(96)[0] and dy > thickness(96)[1]


@pytest.mark.skipif(sys.platform != "win32", reason="Requires Win32 DPI APIs")
def test_native_window_uses_monitor_dpi_and_accepts_suggested_bounds():
    import ctypes as c
    from ctypes import wintypes as w

    from serpens.host import win32

    thread_context = win32.api(win32.user, "GetThreadDpiAwarenessContext", win32.P)
    set_context = win32.api(win32.user, "SetThreadDpiAwarenessContext", win32.P, win32.P)
    window_context = win32.api(win32.user, "GetWindowDpiAwarenessContext", win32.P, w.HWND)
    same_context = win32.api(win32.user, "AreDpiAwarenessContextsEqual", w.BOOL, win32.P, win32.P)
    dpi = win32.api(win32.user, "GetDpiForWindow", w.UINT, w.HWND)
    bounds = win32.api(win32.user, "GetWindowRect", w.BOOL, w.HWND, c.POINTER(w.RECT))
    original = set_context(-1)  # Stand in for a DPI-unaware Python embedder.
    try:
        hwnd = win32.create_window("DPI test")
        assert hwnd
        try:
            assert same_context(thread_context(), -1)
            assert same_context(window_context(hwnd), -4)
            previous = set_context(-4)
            try:
                rectangle = w.RECT()
                assert bounds(hwnd, c.byref(rectangle))
                scale = dpi(hwnd) / 96
                assert rectangle.right - rectangle.left == round(640 * scale)
                assert rectangle.bottom - rectangle.top == round(480 * scale)
                suggested = w.RECT(110, 120, 910, 720)
                win32.send_message(hwnd, 0x02E0, 144 | (144 << 16), c.addressof(suggested))
                assert bounds(hwnd, c.byref(rectangle))
                assert (rectangle.left, rectangle.top, rectangle.right, rectangle.bottom) == (110, 120, 910, 720)
            finally:
                set_context(previous)
        finally:
            win32.destroy_window(hwnd)
    finally:
        set_context(original)
