"""System frame and non-painting resize border for a frameless WebView2 window."""

import ctypes as c
from ctypes import wintypes as w
from functools import cache

from . import win32 as api

WS_THICKFRAME = 0x40000
WS_CHILD = 0x40000000
WM_WINDOWPOSCHANGED = 0x47
WM_DWMCOMPOSITIONCHANGED = 0x31E
WM_NCCALCSIZE = 0x83
WM_NCHITTEST = 0x84
_CLASS = "Serpens.WebView2.ResizeBorder"
_metric = api.api(api.user, "GetSystemMetricsForDpi", c.c_int, c.c_int, w.UINT)
_parent = api.api(api.user, "GetParent", w.HWND, w.HWND)
_get_window = api.api(api.user, "GetWindow", w.HWND, w.HWND, w.UINT)
_menu = api.api(api.user, "GetMenu", w.HMENU, w.HWND)
_monitor = api.api(api.user, "MonitorFromRect", w.HANDLE, api.PTR(w.RECT), w.DWORD)
_set_region = api.api(api.user, "SetWindowRgn", c.c_int, w.HWND, w.HRGN, w.BOOL)
_alpha = api.api(api.user, "SetLayeredWindowAttributes", w.BOOL, w.HWND, w.DWORD, w.BYTE, w.DWORD)
_gdi = c.WinDLL("gdi32", use_last_error=True)
_rect = api.api(_gdi, "CreateRectRgn", w.HRGN, c.c_int, c.c_int, c.c_int, c.c_int)
_combine = api.api(_gdi, "CombineRgn", c.c_int, w.HRGN, w.HRGN, w.HRGN, c.c_int)
_delete = api.api(_gdi, "DeleteObject", w.BOOL, w.HANDLE)
_extend = api.api(c.WinDLL("dwmapi"), "DwmExtendFrameIntoClientArea", api.HRESULT, w.HWND, api.PTR(c.c_int))


def enabled(hwnd):
    mask = api.WS_POPUP | WS_THICKFRAME
    return (api.get_window_data(hwnd, api.GWL_STYLE) & (mask | api.WS_CAPTION | WS_CHILD)) == mask


def normal_frame(hwnd):
    return enabled(hwnd) and not api.is_maximized(hwnd) and not api.is_minimized(hwnd)


def extend_frame(hwnd, extend):
    # WM_NCCALCSIZE leaves no non-client edge. Give DWM one physical pixel
    # on each side without changing the WebView bounds or forcing a corner style.
    edge = int(extend)
    margins = (c.c_int * 4)(edge, edge, edge, edge)
    status = _extend(hwnd, margins)
    if status < 0:
        raise OSError(f"DwmExtendFrameIntoClientArea HRESULT 0x{status & 0xffffffff:08X}")


def thickness(dpi):
    # SM_CXSIZEFRAME, SM_CYSIZEFRAME and SM_CXPADDEDBORDER.
    padding = _metric(92, dpi)
    return _metric(32, dpi) + padding, _metric(33, dpi) + padding


def resize_hit(bounds, x, y, dpi):
    dx, dy = thickness(dpi)
    col = 0 if x < bounds.left + dx else 2 if x >= bounds.right - dx else 1
    row = 0 if y < bounds.top + dy else 2 if y >= bounds.bottom - dy else 1
    # HTTOPLEFT through HTBOTTOMRIGHT, with HTCLIENT in the center.
    return ((13, 12, 14), (10, 1, 11), (16, 15, 17))[row][col]


def client_area(hwnd, lp, default):
    # Both RECT and NCCALCSIZE_PARAMS begin with the proposed window rectangle.
    area = c.cast(lp, api.PTR(w.RECT)).contents
    if api.is_maximized(hwnd):
        info = api.MonitorInfo(size=c.sizeof(api.MonitorInfo))
        if api.monitor_info(_monitor(c.byref(area), 2), c.byref(info)):
            work = info.work
            area.left, area.top = max(area.left, work.left), max(area.top, work.top)
            area.right, area.bottom = min(area.right, work.right), min(area.bottom, work.bottom)
    if _menu(hwnd):
        # Preserve native menu height, including wrapped rows.
        left, top, right, bottom = area.left, area.top, area.right, area.bottom
        default()
        area.top = max(top, area.top - (bottom - area.bottom))
        area.left, area.right, area.bottom = left, right, bottom
    return 0


@api.WIN(c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
def _proc(hwnd, msg, wp, lp):
    if msg == WM_NCHITTEST or msg == 0xA1:  # WM_NCLBUTTONDOWN
        return api.send_message(_parent(hwnd), msg, wp, lp)
    return api.default_window_proc(hwnd, msg, wp, lp)


@cache
def _register():
    instance = api.module_handle(None)
    wc = api.WindowClass(procedure=c.cast(_proc, api.P), instance=instance, class_name=_CLASS)
    if not api.register_class(c.byref(wc)) and c.get_last_error() != 1410:
        raise c.WinError(c.get_last_error())
    return instance


class ResizeBorder:
    """WebView2's child HWND receives pointer events before the top-level HWND."""

    def __init__(self, parent):
        self.parent = parent
        self.hwnd = self.layout = None

    def sync(self, bounds, dpi):
        if not normal_frame(self.parent):
            if self.hwnd:
                api.destroy_window(self.hwnd)
                self.hwnd = self.layout = None
            return
        width, height = bounds
        if not self.hwnd:
            # A layered child leaves the WebView beneath it painted. The lowest
            # non-zero alpha keeps Win32 hit testing enabled.
            self.hwnd = api._create_window(0x80000, _CLASS, "", WS_CHILD, 0, 0, width, height,
                                           self.parent, None, _register(), None)
            if not self.hwnd or not _alpha(self.hwnd, 0, 1, 2):
                raise c.WinError(c.get_last_error())
        if self.layout != (bounds, dpi):
            dx, dy = thickness(dpi)
            outer = _rect(0, 0, width, height)
            inner = _rect(dx, dy, max(dx, width - dx), max(dy, height - dy))
            try:
                if not outer or not inner or not _combine(outer, outer, inner, 4):  # RGN_DIFF
                    raise c.WinError(c.get_last_error())
                if not _set_region(self.hwnd, outer, True):
                    raise c.WinError(c.get_last_error())
                outer = None  # SetWindowRgn transfers ownership to Windows.
            finally:
                if outer:
                    _delete(outer)
                if inner:
                    _delete(inner)
        elif _get_window(self.parent, 5) == self.hwnd:  # GW_CHILD, already above the WebView
            return
        if not api.set_window_pos(self.hwnd, None, 0, 0, width, height, api.SWP_NOACTIVATE | 0x40):
            raise c.WinError(c.get_last_error())
        self.layout = bounds, dpi
