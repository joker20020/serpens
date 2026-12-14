"""Register only explicitly configured combinations on the host UI thread."""

import ctypes as c
from ctypes import wintypes as w


_MOD_NOREPEAT = 0x4000
_user = c.WinDLL("user32", use_last_error=True)
_register = _user.RegisterHotKey
_register.argtypes = [w.HWND, c.c_int, w.UINT, w.UINT]
_register.restype = w.BOOL
_unregister = _user.UnregisterHotKey
_unregister.argtypes = [w.HWND, c.c_int]
_unregister.restype = w.BOOL


class WindowsBackend:
    def register(self, token, modifiers, key):
        if not _register(None, token, modifiers | _MOD_NOREPEAT, key):
            raise c.WinError(c.get_last_error())

    def unregister(self, token):
        if not _unregister(None, token):
            raise c.WinError(c.get_last_error())
