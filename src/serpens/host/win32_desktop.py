"""Win32 desktop state and WebView2 controls tied to one host HWND."""
import ctypes as c
from ctypes import wintypes as w
import logging
import re
import secrets
import sys
import time
import uuid

from . import win32 as api, win32_frame as frame, win32_tray as shell
from .win32 import P, PTR, W, WIN, user, call, check, output, release
from .win32_menu import Menus
from serpens.desktop import pair


def user32(name, result, *args):
    return api.api(user, name, result, *args)


_monitor = user32("MonitorFromWindow", w.HANDLE, w.HWND, w.DWORD)
_ENUM = WIN(w.BOOL, w.HANDLE, w.HDC, PTR(w.RECT), w.LPARAM)
_monitors = user32("EnumDisplayMonitors", w.BOOL, w.HDC, PTR(w.RECT), _ENUM, w.LPARAM)
_monitor_dpi = api.api(c.WinDLL("shcore"), "GetDpiForMonitor", c.c_long, w.HANDLE, c.c_int, PTR(w.UINT), PTR(w.UINT))
_screen = user32("ClientToScreen", w.BOOL, w.HWND, PTR(w.POINT))
_enable = user32("EnableWindow", w.BOOL, w.HWND, w.BOOL)
_enabled = user32("IsWindowEnabled", w.BOOL, w.HWND)
_flash = user32("FlashWindow", w.BOOL, w.HWND, w.BOOL)
_affinity = user32("SetWindowDisplayAffinity", w.BOOL, w.HWND, w.DWORD)
_cursor = user32("SetCursor", w.HANDLE, w.HANDLE)
_position = user32("SetCursorPos", w.BOOL, c.c_int, c.c_int)
_confine = user32("ClipCursor", w.BOOL, PTR(w.RECT))
_parent = user32("SetParent", w.HWND, w.HWND, w.HWND)
_menu = user32("GetSystemMenu", w.HMENU, w.HWND, w.BOOL)
_enable_item = user32("EnableMenuItem", c.c_int, w.HMENU, w.UINT, w.UINT)
_dwm = api.api(c.WinDLL("dwmapi"), "DwmSetWindowAttribute", c.c_long, w.HWND, w.DWORD, P, w.DWORD)
_DWMWA_BORDER_COLOR = 34
_DWMWA_COLOR_NONE = 0xFFFFFFFE
_DWMWA_COLOR_DEFAULT = 0xFFFFFFFF
_finish = api.api(shell._shell, "DragFinish", None, w.HANDLE)
_drop = api.api(shell._shell, "DragQueryFileW", w.UINT, w.HANDLE, w.UINT, W, w.UINT)
_drop_point = api.api(shell._shell, "DragQueryPoint", w.BOOL, w.HANDLE, PTR(w.POINT))
_create_taskbar = api.api(c.WinDLL("ole32"), "CoCreateInstance", c.c_long, P, P, w.DWORD, P, PTR(P))
_FLAG = api.SWP_NOACTIVATE | api.SWP_NOZORDER
_FLAGS = {"resizable": frame.WS_THICKFRAME, "maximizable": 0x10000, "minimizable": 0x20000}
_CURSORS = {"default": 32512, "text": 32513, "wait": 32514, "crosshair": 32515, "move": 32646,
            "not-allowed": 32648, "pointer": 32649, "progress": 32650, "help": 32651,
            "ew-resize": 32644, "ns-resize": 32645, "nesw-resize": 32643, "nwse-resize": 32642}
_EDGES = {"West": 10, "East": 11, "North": 12, "NorthWest": 13, "NorthEast": 14,
          "South": 15, "SouthWest": 16, "SouthEast": 17}


class Monitor(api.MonitorInfo):
    _fields_ = [("device", w.WCHAR * 32)]


class MinMaxInfo(c.Structure):
    _fields_ = [("reserved", w.POINT), ("max_size", w.POINT), ("max_position", w.POINT),
                ("min_track", w.POINT), ("max_track", w.POINT)]

    def maximize_in_work_area(self, info):
        # WM_NCCALCSIZE only clips the client. The outer HWND must also
        # leave the taskbar uncovered. Maximize offsets are monitor-relative.
        work, screen = info.work, info.monitor
        self.max_position = w.POINT(work.left - screen.left, work.top - screen.top)
        self.max_size = w.POINT(work.right - work.left, work.bottom - work.top)


def required(ok):
    if not ok:
        raise c.WinError(c.get_last_error())


def rect(rectangle):
    return {"position": {"x": rectangle.left, "y": rectangle.top},
            "size": {"width": rectangle.right - rectangle.left, "height": rectangle.bottom - rectangle.top}}


def monitor(handle):
    if not handle:
        return None
    data = Monitor(size=c.sizeof(Monitor))
    required(api.monitor_info(handle, c.byref(data)))
    x, y = w.UINT(), w.UINT()
    check(_monitor_dpi(handle, 0, c.byref(x), c.byref(y)))
    return dict(rect(data.monitor), name=data.device, primary=bool(data.flags & 1),
                scaleFactor=x.value / 96, workArea=rect(data.work))


def monitors():
    handles = []
    callback = _ENUM(lambda handle, *_: handles.append(handle) is None)
    required(_monitors(None, None, callback, 0))
    return [monitor(handle) for handle in handles]


def taskbar():
    value = P()
    cls = uuid.UUID("56fdf344-fd6d-11d0-958a-006097c9a090").bytes_le
    iid = uuid.UUID("ea1afb91-9e28-4b86-90e9-9e9f8a5eefaf").bytes_le
    check(_create_taskbar(cls, None, 1, iid, c.byref(value)))
    try:
        call(value, 3, ())
    except BaseException:
        release(value)
        raise
    return value


def system_theme():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return "light" if winreg.QueryValueEx(key, "AppsUseLightTheme")[0] else "dark"
    except OSError:
        return "light"


def files(handle):
    count = min(32, _drop(handle, 0xffffffff, None, 0))
    names = []
    budget = 4000
    for index in range(count):
        size = _drop(handle, index, None, 0)
        if not size or size > budget:
            break
        path = c.create_unicode_buffer(size + 1)
        if _drop(handle, index, path, size + 1):
            names.append(path.value)
            budget -= size
    return names


def icon_path(window, name):
    from pathlib import Path
    relative = Path(name)
    root = window.app.config.root / "icons"
    path = (root / relative).resolve()
    if (relative.anchor or ".." in relative.parts or not path.is_relative_to(root)
            or path.suffix.lower() != ".ico" or not path.is_file()):
        raise ValueError("Expected a packaged icon under icons/")
    return path


class Desktop:
    def __init__(self, window):
        self.window, self.hwnd = window, window.hwnd
        self.minimum = self.maximum = self.previous = self.closing = self.custom_theme = None
        self.full = self.grabbed = self.bottom = False
        self.shadow = True
        self.frame_extended = False
        self.closable = True
        self.cursor = None
        self.auto_resize = False
        self.bar = None
        self.icons = ()
        self.drop_target = None
        self.menus = Menus(window)
        self.border = frame.ResizeBorder(self.hwnd)
        self.proc = shell._SUBCLASS(self.process)
        required(shell._set_subclass(self.hwnd, self.proc, 1, 0))

    def attach(self, parent, embedded):
        if embedded:
            style = api.get_window_data(self.hwnd, -16)
            api.set_window_data(self.hwnd, -16, (style & ~(api.WS_POPUP | api.WS_OVERLAPPEDWINDOW)) | frame.WS_CHILD)
            c.set_last_error(0)
            if not _parent(self.hwnd, parent.hwnd) and c.get_last_error():
                raise c.WinError(c.get_last_error())
            self.place(0, 0, 0, 0, _FLAG | api.SWP_NOSIZE | api.SWP_FRAMECHANGED)
        else:
            if getattr(parent, "embedded", False):
                raise ValueError("An owned window needs a top-level owner")
            c.set_last_error(0)
            if not api.set_window_data(self.hwnd, -8, parent.hwnd) and c.get_last_error():
                raise c.WinError(c.get_last_error())

    def reset_document(self):
        if self.grabbed:
            _confine(None)
            self.grabbed = False
        self.cursor = None
        if self.drop_target:
            self.drop_target.names = []
        self.menus.reset()
        if self.closing:
            self.closing = None
            shell.post_message(self.hwnd, 0x10, 0, 0)

    def close(self):
        self.reset_document()
        if self.drop_target:
            self.drop_target.close()
        if self.window.alive:
            shell._remove_subclass(self.hwnd, self.proc, 1)
        for icon in self.icons:
            api.destroy_icon(icon)
        self.icons = ()
        release(self.bar)
        self.auto_resize = False
        self.bar = None

    def event(self, name, payload):
        if self.window.ready:
            return self.window.session.system_event(name, payload)
        return 0

    def sync_frame(self):
        extend = self.shadow and not self.full and not self.window.is_menu and frame.normal_frame(self.hwnd)
        if extend == self.frame_extended:
            return
        # DWM can send nested window messages while applying the margins.
        self.frame_extended = extend
        try:
            frame.extend_frame(self.hwnd, extend)
        except OSError:
            self.frame_extended = not extend
            raise
        if sys.getwindowsversion().build >= 22000:
            # At high DPI the system stroke would cover the WebView's top rows.
            self.attribute(_DWMWA_BORDER_COLOR, _DWMWA_COLOR_NONE if extend else _DWMWA_COLOR_DEFAULT)

    def process(self, hwnd, msg, wp, lp, *_):
        try:
            if msg == frame.WM_DWMCOMPOSITIONCHANGED:
                self.frame_extended = False
                self.sync_frame()
            elif msg == frame.WM_WINDOWPOSCHANGED:
                self.sync_frame()
            if msg == frame.WM_NCCALCSIZE and lp and frame.enabled(hwnd):
                return frame.client_area(hwnd, lp, lambda: shell._default_subclass(hwnd, msg, wp, lp))
            if msg == frame.WM_NCHITTEST and frame.enabled(hwnd):
                # Convert signed screen coordinates, including monitors to the left of the primary.
                x, y = c.c_short(lp).value, c.c_short(lp >> 16).value
                if self.menus.bar and y < self.bounds(True).top:
                    return shell._default_subclass(hwnd, msg, wp, lp)
                if api.is_maximized(hwnd):
                    return 1
                return frame.resize_hit(self.bounds(), x, y, api.window_dpi(hwnd))
            if msg == 2 and self.drop_target:
                self.drop_target.close()
            if msg == 0x10:  # WM_CLOSE
                if not self.closable or self.closing:
                    return 0
                token = secrets.token_hex(12)
                if self.event("close-requested", {"id": token}):
                    self.closing = (token, time.monotonic() + 2)
                    return 0
            if msg == 0x24 and lp:  # WM_GETMINMAXINFO
                result = shell._default_subclass(hwnd, msg, wp, lp)
                limits = c.cast(lp, PTR(MinMaxInfo)).contents
                if not self.full and frame.enabled(hwnd):
                    info = api.MonitorInfo(size=c.sizeof(api.MonitorInfo))
                    if api.monitor_info(_monitor(hwnd, 2), c.byref(info)):  # MONITOR_DEFAULTTONEAREST
                        limits.maximize_in_work_area(info)
                if self.minimum:
                    limits.min_track = w.POINT(*self.minimum)
                if self.maximum:
                    limits.max_track = w.POINT(*self.maximum)
                return result
            if msg == 0x20 and self.cursor is not None and lp & 0xffff == 1:
                _cursor(self.cursor)
                return 1
            if msg in (0x1A, 0x31A) and not self.custom_theme:
                self.event("theme-changed", {"theme": system_theme()})
            if msg == 0x218 and wp in (4, 7, 18):
                self.event("suspended" if wp == 4 else "resumed", {})
            if msg == 0x233 and self.drop_target:  # WM_DROPFILES
                try:
                    point = w.POINT()
                    _drop_point(wp, c.byref(point))
                    self.event("drag-drop", {"position": {"x": point.x, "y": point.y}, "paths": files(wp)})
                finally:
                    _finish(wp)
                return 0
            if self.menus.message(msg, wp, lp):
                return 0
        except Exception:
            logging.getLogger(__name__).exception("Desktop message failed")
        return shell._default_subclass(hwnd, msg, wp, lp)

    def tick(self):
        if self.closing and time.monotonic() >= self.closing[1]:
            self.closing = None
            api.destroy_window(self.hwnd)
            return
        if not self.window.ready or not self.window.bounds or not self.window.position:
            return
        if self.auto_resize:
            self.fill_parent()
        current = (self.window.bounds[2:], self.window.position, api.window_dpi(self.hwnd),
                   api.foreground_window() == self.hwnd)
        self.border.sync(current[0], current[2])
        before, self.previous = self.previous, current
        if before is None or current == before:
            return
        size, pos, dpi, focus = current
        if size != before[0]:
            self.event("resize", dict(zip(("width", "height"), size)))
        if pos != before[1]:
            self.event("move", dict(zip(("x", "y"), pos)))
        if dpi != before[2]:
            self.event("scale-change", {"scaleFactor": dpi / 96})
        if focus != before[3]:
            if not focus and self.grabbed:
                _confine(None)
                self.grabbed = False
            if focus and self.bottom:
                self.place(0, 0, 0, 0, 19, 1)
            self.event("focus" if focus else "blur", {})

    def bounds(self, inner=False):
        value = w.RECT()
        if inner:
            required(api.client_rect(self.hwnd, c.byref(value)))
            origin = w.POINT()
            required(_screen(self.hwnd, c.byref(origin)))
            value.left += origin.x
            value.right += origin.x
            value.top += origin.y
            value.bottom += origin.y
        else:
            required(api.window_rect(self.hwnd, c.byref(value)))
        return value

    def fill_parent(self):
        parent = self.window.app.windows.get(self.window.parent)
        if not parent or not parent.alive or not parent.bounds:
            return
        size = parent.bounds[2:]
        if min(size) > 0 and (size != self.window.bounds[2:]
                              or self.control("outer-position", None) != {"x": 0, "y": 0}):
            self.place(0, 0, *size)

    def place(self, x, y, width, height, flags=_FLAG, after=None):
        required(api.set_window_pos(self.hwnd, after, x, y, width, height, flags))

    def attribute(self, index, value):
        number = c.c_int(value)
        check(_dwm(self.hwnd, index, c.byref(number), 4))

    def fullscreen(self, enable, name=None):
        if getattr(self.window, "embedded", False):
            raise NotImplementedError
        if enable:
            screen = (next((item for item in monitors() if item["name"] == name), None)
                      if name else monitor(_monitor(self.hwnd, 2)))
            if not screen:
                raise ValueError("Monitor unavailable")
            if not self.full:
                style = api.get_window_data(self.hwnd, -16)
                self.full = (style, self.bounds())
                api.set_window_data(self.hwnd, -16, style & ~api.WS_OVERLAPPEDWINDOW | api.WS_POPUP)
            self.place(*pair(screen["position"]), *pair(screen["size"], size=True), _FLAG | api.SWP_FRAMECHANGED)
        elif self.full:
            style, old = self.full
            api.set_window_data(self.hwnd, -16, style)
            self.place(old.left, old.top, old.right - old.left, old.bottom - old.top, _FLAG | api.SWP_FRAMECHANGED)
            self.full = False
            self.sync_frame()

    def style(self, index, mask, enable):
        old = api.get_window_data(self.hwnd, index)
        c.set_last_error(0)
        if not api.set_window_data(self.hwnd, index, old | mask if enable else old & ~mask) and c.get_last_error():
            raise c.WinError(c.get_last_error())
        self.place(0, 0, 0, 0, _FLAG | 3 | api.SWP_FRAMECHANGED)

    def profile(self, action, value):
        from concurrent.futures import Future
        view = api.query(self.window.view, "f75f09a8-667e-4983-88d6-c8773f315e84")
        profile = extended = None
        try:
            profile = output(view, 105, P)
            name = api.string(profile, 3)
            if action == "profiles":
                return [name]
            if value.get("id", name) != name:
                raise ValueError("Only the current profile may be cleared")
            extended = api.query(profile, "fa740d4b-5eae-4344-a8ad-74be31925397")
            result = Future()

            def completed(status):
                if not result.done():
                    result.set_result(True if status >= 0 else {"error": "NATIVE_ERROR"})

            with self.window.app.callback("e9710a06-1d1d-49b2-8234-226f35846ae5", (api.HRESULT,), completed) as done:
                call(extended, 12, (P,), done)
            return result
        finally:
            release(extended)
            release(profile)
            release(view)

    def control(self, action, value):
        hwnd = self.hwnd
        if action in {"inner-size", "outer-size", "inner-position", "outer-position"}:
            which, field = action.split("-")
            result = rect(self.bounds(which == "inner"))[field]
            if field == "position" and getattr(self.window, "embedded", False):
                parent = self.window.app.windows[self.window.parent].desktop.bounds(True)
                result["x"] -= parent.left
                result["y"] -= parent.top
            return result
        if action == "set-auto-resize":
            if not getattr(self.window, "embedded", False):
                raise ValueError("Expected an embedded WebView")
            self.auto_resize = value
            return True
        if action == "scale-factor":
            return api.window_dpi(hwnd) / 96
        if action == "available-monitors":
            return monitors()
        if action == "primary-monitor":
            return monitor(api.monitor_from_point(w.POINT(), 1))
        if action == "current-monitor":
            return monitor(_monitor(hwnd, 2))
        if action == "monitor-from-point":
            return monitor(api.monitor_from_point(w.POINT(*pair(value)), 0))
        if action == "cursor-position":
            point = w.POINT()
            required(api.get_cursor(c.byref(point)))
            return {"x": point.x, "y": point.y}
        if action == "is-focused":
            return api.foreground_window() == hwnd
        if action == "is-enabled":
            return bool(_enabled(hwnd))
        if action == "is-minimized":
            return bool(api.is_minimized(hwnd))
        if action == "is-fullscreen":
            return bool(self.full)
        if action == "is-closable":
            return self.closable
        if action == "is-always-on-top":
            return bool(api.get_window_data(hwnd, -20) & 8)
        if action == "theme":
            return self.custom_theme or system_theme()
        if action.startswith("is-") and action[3:] in _FLAGS:
            return bool(api.get_window_data(hwnd, -16) & _FLAGS[action[3:]])
        if action.startswith("set-") and action[4:] in _FLAGS:
            self.style(-16, _FLAGS[action[4:]], value)
        elif action == "set-enabled":
            _enable(hwnd, value)
        elif action == "set-closable":
            _enable_item(_menu(hwnd, False), 0xf060, 0 if value else 1)
            self.closable = value
        elif action in {"set-always-on-top", "set-always-on-bottom"}:
            self.bottom = action.endswith("bottom") and value
            self.place(0, 0, 0, 0, 19, (1 if self.bottom else -1) if value else -2)
        elif action == "set-skip-taskbar":
            self.style(-20, 0x80, value)
        elif action == "set-focusable":
            self.style(-20, 0x08000000, not value)
        elif action == "set-content-protected":
            required(_affinity(hwnd, 0x11 if value else 0))
        elif action == "set-ignore-cursor-events":
            self.style(-20, 0x80020, value)
        elif action == "set-shadow":
            self.attribute(2, 2 if value else 1)
            self.shadow = value
            self.sync_frame()
        elif action in {"set-effects", "clear-effects"}:
            self.attribute(38, {None: 1, "mica": 2, "acrylic": 3, "tabbed": 4}[value])
        elif action == "set-theme":
            if value not in ("dark", "light", "system"):
                raise ValueError(value)
            self.custom_theme = None if value == "system" else value
            theme = self.custom_theme or system_theme()
            self.attribute(20, int(theme == "dark"))
            self.event("theme-changed", {"theme": theme})
        elif action == "set-position":
            self.place(*pair(value), 0, 0, _FLAG | 1)
        elif action in {"set-size", "set-outer-size"}:
            width, height = pair(value, size=True)
            if action == "set-size":
                outer = rect(self.bounds())["size"]
                inner = rect(self.bounds(True))["size"]
                width += outer["width"] - inner["width"]
                height += outer["height"] - inner["height"]
            self.place(0, 0, width, height, _FLAG | 2)
        elif action in {"set-min-size", "set-max-size", "set-size-constraints"}:
            limits = {"min": self.minimum, "max": self.maximum}
            for key, size in (value if action == "set-size-constraints" else {action[4:7]: value}).items():
                limits[key] = pair(size, size=True) if size else None
            lo, hi = limits.values()
            if lo and hi and any(a > b for a, b in zip(lo, hi)):
                raise ValueError("Minimum size exceeds maximum")
            self.minimum, self.maximum = lo, hi
        elif action == "center":
            area = monitor(_monitor(hwnd, 2))["workArea"]
            width, height = pair(rect(self.bounds())["size"], size=True)
            self.place(area["position"]["x"] + (area["size"]["width"] - width) // 2,
                       area["position"]["y"] + (area["size"]["height"] - height) // 2, 0, 0, _FLAG | 1)
        elif action == "set-fullscreen":
            self.fullscreen(value)
        elif action == "set-fullscreen-on-monitor":
            if not any(item["name"] == value for item in monitors()):
                raise ValueError("Monitor unavailable")
            self.fullscreen(True, value)
        elif action == "set-cursor-position":
            if api.foreground_window() != hwnd:
                raise ValueError("Window is not active")
            required(_position(*pair(value)))
        elif action == "set-cursor-grab":
            if value and api.foreground_window() != hwnd:
                raise ValueError("Window is not active")
            required(_confine(c.byref(self.bounds(True)) if value else None))
            self.grabbed = value
        elif action in {"set-cursor-visible", "set-cursor-icon"}:
            self.cursor = (api.load_cursor(None, _CURSORS[value if action == "set-cursor-icon" else "default"])
                           if value else 0)
            if api.foreground_window() == hwnd:
                _cursor(self.cursor)
        elif action == "start-resize-dragging":
            point = w.POINT()
            edge = _EDGES[value]
            if not (api.get_key_state(1) & 0x8000 and api.get_cursor(c.byref(point))):
                raise ValueError("Resize requires an active pointer press")
            api.release_capture()
            api.send_message(hwnd, 0x00a1, edge, (point.x & 0xffff) | (point.y & 0xffff) << 16)
        elif action == "request-attention":
            _flash(hwnd, True)
        elif action == "set-icon":
            icons = api.load_window_icons(icon_path(self.window, value))
            api.set_window_icons(hwnd, icons)
            for icon in self.icons:
                api.destroy_icon(icon)
            self.icons = icons
        elif action in {"set-progress-bar", "set-overlay-icon"}:
            self.bar = self.bar or taskbar()
            if action == "set-progress-bar":
                state = {"none": 0, "indeterminate": 1, "normal": 2, "error": 4, "paused": 8}[value["state"]]
                if not 0 <= value["progress"] <= 100:
                    raise ValueError("Invalid taskbar progress")
                if state > 1:
                    call(self.bar, 9, (w.HWND, c.c_uint64, c.c_uint64), hwnd, value["progress"], 100)
                call(self.bar, 10, (w.HWND, c.c_int), hwnd, state)
            else:
                icons = api.load_window_icons(icon_path(self.window, value)) if value else ()
                try:
                    call(self.bar, 18, (w.HWND, w.HICON, W), hwnd, icons[0] if icons else None, None)
                finally:
                    for icon in icons:
                        api.destroy_icon(icon)
        elif action in {"set-zoom", "zoom", "set-background-color"}:
            if not self.window.controller:
                raise ValueError("Controller is not ready")
            if action == "zoom":
                return output(self.window.controller, 7, c.c_double)
            if action == "set-zoom":
                call(self.window.controller, 8, (c.c_double,), value)
            else:
                if not re.fullmatch("#[0-9a-fA-F]{6}(?:00|[fF]{2})?", value):
                    raise ValueError(value)
                controller = api.query(self.window.controller, "c979903e-d4ca-4228-92eb-47ee3fa96eab")
                try:
                    color = bytes.fromhex((value[7:] or "ff") + value[1:7])
                    call(controller, 27, (c.c_uint32,), int.from_bytes(color, "little"))
                finally:
                    release(controller)
        elif action == "prevent-close":
            if not self.closing or value != self.closing[0]:
                raise ValueError("Close request expired")
            self.closing = None
        elif action == "destroy":
            api.destroy_window(hwnd)
        else:
            raise NotImplementedError(action)
        return True
