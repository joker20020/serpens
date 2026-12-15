"""Small Win32 and IUnknown binding used by the WebView2 adapter."""

from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
from functools import cache
import uuid

from serpens.config import DEFAULT_HEIGHT, DEFAULT_WIDTH


P = c.c_void_p
HRESULT = c.c_long
W = c.c_wchar_p
PTR = c.POINTER
TOKEN = c.c_int64
WIN = c.WINFUNCTYPE
user = c.WinDLL("user32", use_last_error=True)
kernel = c.WinDLL("kernel32", use_last_error=True)
ole = c.OleDLL("ole32")


def api(lib, name, result, *args):
    function = getattr(lib, name)
    function.restype = result
    function.argtypes = args
    return function


class WindowClass(c.Structure):
    _fields_ = [
        ("style", w.UINT), ("procedure", P), ("class_extra", c.c_int), ("window_extra", c.c_int),
        ("instance", w.HINSTANCE), ("icon", w.HICON), ("cursor", w.HANDLE),
        ("background", w.HBRUSH), ("menu_name", W), ("class_name", W),
    ]


_create_window = api(
    user, "CreateWindowExW", w.HWND, w.DWORD, W, W, w.DWORD,
    c.c_int, c.c_int, c.c_int, c.c_int, w.HWND, w.HMENU, w.HINSTANCE, P,
)
register_class = api(user, "RegisterClassW", w.WORD, PTR(WindowClass))
default_window_proc = api(user, "DefWindowProcW", c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
load_cursor = api(user, "LoadCursorW", w.HANDLE, w.HINSTANCE, P)
load_image = api(user, "LoadImageW", w.HANDLE, w.HINSTANCE, W, w.UINT, c.c_int, c.c_int, w.UINT)
system_metric = api(user, "GetSystemMetrics", c.c_int, c.c_int)
send_message = api(user, "SendMessageW", c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
destroy_icon = api(user, "DestroyIcon", w.BOOL, w.HICON)
module_handle = api(kernel, "GetModuleHandleW", w.HINSTANCE, W)
destroy_window = api(user, "DestroyWindow", w.BOOL, w.HWND)
is_window = api(user, "IsWindow", w.BOOL, w.HWND)
show_window = api(user, "ShowWindow", w.BOOL, w.HWND, c.c_int)
set_window_text = api(user, "SetWindowTextW", w.BOOL, w.HWND, W)
get_window_text = api(user, "GetWindowTextW", c.c_int, w.HWND, W, c.c_int)
get_window_data = api(user, "GetWindowLongPtrW", c.c_ssize_t, w.HWND, c.c_int)
set_window_data = api(user, "SetWindowLongPtrW", c.c_ssize_t, w.HWND, c.c_int, c.c_ssize_t)
client_rect = api(user, "GetClientRect", w.BOOL, w.HWND, PTR(w.RECT))
window_rect = api(user, "GetWindowRect", w.BOOL, w.HWND, PTR(w.RECT))
set_window_pos = api(user, "SetWindowPos", w.BOOL, w.HWND, w.HWND, c.c_int, c.c_int, c.c_int, c.c_int, w.UINT)
window_dpi = api(user, "GetDpiForWindow", w.UINT, w.HWND)
set_thread_dpi = api(user, "SetThreadDpiAwarenessContext", P, P)
peek_message = api(user, "PeekMessageW", w.BOOL, PTR(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT)
translate_message = api(user, "TranslateMessage", w.BOOL, PTR(w.MSG))
dispatch_message = api(user, "DispatchMessageW", c.c_ssize_t, PTR(w.MSG))
co_initialize = api(ole, "CoInitializeEx", HRESULT, P, w.DWORD)
co_uninitialize = api(ole, "CoUninitialize", None)
free = api(ole, "CoTaskMemFree", None, P)


HOST_WINDOW_CLASS = "Serpens.WebView2.HostWindow"
CW_USEDEFAULT = -2147483648
WS_OVERLAPPEDWINDOW = 0x00CF0000
WS_POPUP = 0x80000000
WS_CAPTION = 0x00C00000
GWL_STYLE = -16
SWP_FRAMECHANGED = 0x0020
SWP_NOSIZE = 0x0001
is_maximized = api(user, "IsZoomed", w.BOOL, w.HWND)
is_visible = api(user, "IsWindowVisible", w.BOOL, w.HWND)
is_minimized = api(user, "IsIconic", w.BOOL, w.HWND)
get_ancestor = api(user, "GetAncestor", w.HWND, w.HWND, w.UINT)
get_key_state = api(user, "GetAsyncKeyState", c.c_short, c.c_int)
release_capture = api(user, "ReleaseCapture", w.BOOL)
get_cursor = api(user, "GetCursorPos", w.BOOL, PTR(w.POINT))
text_length = api(user, "GetWindowTextLengthW", c.c_int, w.HWND)
WM_DPICHANGED = 0x02E0
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_NOMOVE = 0x0002
PER_MONITOR_AWARE_V2 = -4
BASE_DPI = 96


@contextmanager
def per_monitor_dpi():
    previous = set_thread_dpi(PER_MONITOR_AWARE_V2)
    if not previous:
        raise c.WinError(c.get_last_error())
    try:
        yield
    finally:
        set_thread_dpi(previous)


@WIN(c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
def _host_window_proc(hwnd, message, wparam, lparam):
    if message == WM_DPICHANGED and lparam:
        rectangle = c.cast(lparam, PTR(w.RECT)).contents
        if set_window_pos(hwnd, None, rectangle.left, rectangle.top,
                          rectangle.right - rectangle.left, rectangle.bottom - rectangle.top,
                          SWP_NOZORDER | SWP_NOACTIVATE):
            return 0
    return default_window_proc(hwnd, message, wparam, lparam)


@cache
def _register_host_window():
    instance = module_handle(None)
    if not instance:
        raise c.WinError(c.get_last_error())
    # A top-level host needs the standard caption and sizing behavior of DefWindowProc.
    window_class = WindowClass(
        style=0x0008,  # CS_DBLCLKS
        procedure=c.cast(_host_window_proc, P),
        instance=instance,
        cursor=load_cursor(None, 32512),  # IDC_ARROW
        background=6,  # COLOR_WINDOW + 1
        class_name=HOST_WINDOW_CLASS,
    )
    if not register_class(c.byref(window_class)):
        error = c.get_last_error()
        if error != 1410:  # ERROR_CLASS_ALREADY_EXISTS
            raise c.WinError(error)
    return instance


class MonitorInfo(c.Structure):
    _fields_ = [("size", w.DWORD), ("monitor", w.RECT), ("work", w.RECT), ("flags", w.DWORD)]


foreground_window = api(user, "GetForegroundWindow", w.HWND)
monitor_from_point = api(user, "MonitorFromPoint", w.HANDLE, w.POINT, w.DWORD)
monitor_info = api(user, "GetMonitorInfoW", w.BOOL, w.HANDLE, PTR(MonitorInfo))


def configure_menu_window(hwnd):
    style = get_window_data(hwnd, -20)  # GWL_EXSTYLE
    set_window_data(hwnd, -20, style | 0x80)  # WS_EX_TOOLWINDOW


def position_menu(hwnd, x, y):
    point = w.POINT(x or 0, y or 0)
    if (x is None or y is None or x == y == -1) and not get_cursor(c.byref(point)):
        return False
    monitor = monitor_from_point(point, 2)  # MONITOR_DEFAULTTONEAREST
    info = MonitorInfo(size=c.sizeof(MonitorInfo))
    bounds = w.RECT()
    if not monitor_info(monitor, c.byref(info)) or not window_rect(hwnd, c.byref(bounds)):
        return False
    work = info.work
    width = min(bounds.right - bounds.left, work.right - work.left)
    height = min(bounds.bottom - bounds.top, work.bottom - work.top)
    left = max(work.left, min(point.x, work.right - width))
    top = max(work.top, min(point.y - height, work.bottom - height))
    if point.y - height < work.top:
        top = max(work.top, min(point.y, work.bottom - height))
    return bool(set_window_pos(hwnd, -1, left, top, width, height, SWP_NOACTIVATE))  # HWND_TOPMOST


def set_decorations(hwnd, enabled):
    current = get_window_data(hwnd, GWL_STYLE) & 0xffffffff
    style = current & ~(WS_OVERLAPPEDWINDOW | WS_POPUP)
    style |= WS_OVERLAPPEDWINDOW if enabled else WS_POPUP
    if style == current:
        return
    c.set_last_error(0)
    if not set_window_data(hwnd, GWL_STYLE, style) and c.get_last_error():
        raise c.WinError(c.get_last_error())
    flags = SWP_FRAMECHANGED | SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE
    if not set_window_pos(hwnd, None, 0, 0, 0, 0, flags):
        raise c.WinError(c.get_last_error())


def start_dragging(hwnd):
    point = w.POINT()
    if get_key_state(1) & 0x8000 and get_cursor(c.byref(point)):  # VK_LBUTTON
        release_capture()
        coords = (point.x & 0xffff) | ((point.y & 0xffff) << 16)
        send_message(hwnd, 0x00A1, 2, coords)  # WM_NCLBUTTONDOWN, HTCAPTION


def create_window(title, width=DEFAULT_WIDTH, height=DEFAULT_HEIGHT):
    instance = _register_host_window()
    with per_monitor_dpi():
        hwnd = _create_window(0, HOST_WINDOW_CLASS, title, WS_OVERLAPPEDWINDOW,
                              CW_USEDEFAULT, CW_USEDEFAULT, width, height,
                              None, None, instance, None)
        if not hwnd:
            raise c.WinError(c.get_last_error())
        dpi = window_dpi(hwnd)
        if dpi and dpi != BASE_DPI and not set_window_pos(
            hwnd, None, 0, 0, round(width * dpi / BASE_DPI), round(height * dpi / BASE_DPI),
            SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE,
        ):
            error = c.WinError(c.get_last_error())
            destroy_window(hwnd)
            raise error
        return hwnd


def load_window_icons(path):
    icons = []
    # The dimensions follow ICON_SMALL and ICON_BIG order for WM_SETICON.
    for width_metric, height_metric in ((49, 50), (11, 12)):
        # IMAGE_ICON with LR_LOADFROMFILE returns an icon owned by the application.
        icon = load_image(None, str(path), 1, system_metric(width_metric), system_metric(height_metric), 0x0010)
        if not icon:
            error = c.get_last_error()
            for loaded in icons:
                destroy_icon(loaded)
            raise c.WinError(error, f"Could not load window icon {path}")
        icons.append(icon)
    return tuple(icons)


def set_window_icons(hwnd, icons):
    for size, icon in enumerate(icons):
        send_message(hwnd, 0x0080, size, icon)  # WM_SETICON


def check(status):
    if status < 0:
        raise OSError(f"WebView2 HRESULT 0x{status & 0xffffffff:08X}")


def webview2_version(loader):
    query_version = api(
        c.WinDLL(str(loader)), "GetAvailableCoreWebView2BrowserVersionString", HRESULT, W, PTR(P)
    )
    version = P()
    status = query_version(None, c.byref(version))
    if status & 0xffffffff != 0x80070002:  # HRESULT_FROM_WIN32(ERROR_FILE_NOT_FOUND)
        check(status)
        if version:
            try:
                return c.wstring_at(version)
            finally:
                free(version)

    from .webview2_runtime import WebView2RuntimeMissing

    raise WebView2RuntimeMissing("Microsoft Edge WebView2 Evergreen Runtime is unavailable")


def method(interface, slot, result, signature, *args):
    vtable = c.cast(interface, PTR(PTR(P))).contents
    return WIN(result, P, *signature)(vtable[slot])(interface, *args)


def call(interface, slot, signature, *args):
    check(method(interface, slot, HRESULT, signature, *args))


def output(interface, slot, kind):
    value = kind()
    call(interface, slot, (PTR(kind),), c.byref(value))
    return value.value


def string(interface, slot):
    value = output(interface, slot, P)
    try:
        return c.wstring_at(value) if value else ""
    finally:
        free(value)


def query(interface, iid):
    value = P()
    identifier = (c.c_byte * 16).from_buffer_copy(uuid.UUID(iid).bytes_le)
    call(interface, 0, (P, PTR(P)), c.byref(identifier), c.byref(value))
    return value.value


def add_ref(interface):
    return method(interface, 1, w.ULONG, ())


def release(interface):
    if interface:
        method(interface, 2, w.ULONG, ())


class Callback:
    """Implement the event/completion IUnknown interfaces WebView2 consumes."""

    def __init__(self, iid, signature, handler, on_error):
        self.references = 1
        interfaces = (uuid.UUID(iid).bytes_le, uuid.UUID("00000000-0000-0000-c000-000000000046").bytes_le)

        @WIN(HRESULT, P, P, PTR(P))
        def query_interface(this, candidate, result):
            if not result:
                return -2147467261  # E_POINTER
            result[0] = None
            if c.string_at(candidate, 16) not in interfaces:
                return -2147467262  # E_NOINTERFACE
            result[0] = this
            retain(this)
            return 0

        @WIN(w.ULONG, P)
        def retain(_):
            self.references += 1
            return self.references

        @WIN(w.ULONG, P)
        def drop(_):
            self.references -= 1
            return self.references

        @WIN(HRESULT, P, *signature)
        def invoke(_, *args):
            try:
                handler(*args)
            except Exception as error:
                on_error(error)
                return -2147467259  # E_FAIL
            return 0

        self.functions = query_interface, retain, drop, invoke
        vtable_type = P * len(self.functions)
        self.vtable = vtable_type(*(c.cast(fn, P) for fn in self.functions))
        self.instance = c.cast(self.vtable, P)
        self.pointer = c.byref(self.instance)
