"""Small Win32 and IUnknown binding used by the WebView2 adapter."""

import ctypes as c
from ctypes import wintypes as w
import uuid


P = c.c_void_p
HRESULT = c.c_long
W = c.c_wchar_p
PTR = c.POINTER
TOKEN = c.c_int64
WIN = c.WINFUNCTYPE
user = c.WinDLL("user32", use_last_error=True)
ole = c.OleDLL("ole32")


def api(lib, name, result, *args):
    function = getattr(lib, name)
    function.restype = result
    function.argtypes = args
    return function


create_window = api(
    user, "CreateWindowExW", w.HWND, w.DWORD, W, W, w.DWORD,
    c.c_int, c.c_int, c.c_int, c.c_int, w.HWND, w.HMENU, w.HINSTANCE, P,
)
destroy_window = api(user, "DestroyWindow", w.BOOL, w.HWND)
is_window = api(user, "IsWindow", w.BOOL, w.HWND)
show_window = api(user, "ShowWindow", w.BOOL, w.HWND, c.c_int)
set_window_text = api(user, "SetWindowTextW", w.BOOL, w.HWND, W)
get_window_text = api(user, "GetWindowTextW", c.c_int, w.HWND, W, c.c_int)
get_window_data = api(user, "GetWindowLongPtrW", c.c_ssize_t, w.HWND, c.c_int)
set_window_data = api(user, "SetWindowLongPtrW", c.c_ssize_t, w.HWND, c.c_int, c.c_ssize_t)
client_rect = api(user, "GetClientRect", w.BOOL, w.HWND, PTR(w.RECT))
peek_message = api(user, "PeekMessageW", w.BOOL, PTR(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT)
translate_message = api(user, "TranslateMessage", w.BOOL, PTR(w.MSG))
dispatch_message = api(user, "DispatchMessageW", c.c_ssize_t, PTR(w.MSG))
co_initialize = api(ole, "CoInitializeEx", HRESULT, P, w.DWORD)
co_uninitialize = api(ole, "CoUninitialize", None)
free = api(ole, "CoTaskMemFree", None, P)


def check(status):
    if status < 0:
        raise OSError(f"WebView2 HRESULT 0x{status & 0xffffffff:08X}")


def webview2_version(loader):
    query_version = api(
        c.WinDLL(str(loader)), "GetAvailableCoreWebView2BrowserVersionString", HRESULT, W, PTR(P)
    )
    version = P()
    check(query_version(None, c.byref(version)))
    try:
        return c.wstring_at(version)
    finally:
        free(version)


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
