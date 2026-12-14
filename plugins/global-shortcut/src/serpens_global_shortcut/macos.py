"""AppKit main-loop integration using Carbon event hot keys."""

import ctypes as c
from ctypes.util import find_library
import logging


# Carbon's ANSI virtual key codes describe positions on the US keyboard.
_ANSI = dict(zip(map(ord, "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"), (
    0, 11, 8, 2, 14, 3, 5, 4, 34, 38, 40, 37, 46, 45, 31, 35, 12, 15, 1, 17, 32, 9, 13, 7, 16, 6,
    29, 18, 19, 20, 21, 23, 22, 26, 28, 25,
), strict=True))
_ANSI.update({32: 49, 13: 36})
_ANSI.update(enumerate((122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103), 112))
_SIGNATURE = int.from_bytes(b"Srpn", "big")
_VOID = c.c_void_p
_U32 = c.c_uint32
_STATUS = c.c_int32
_HANDLER = c.CFUNCTYPE(_STATUS, _VOID, _VOID, _VOID)


class Pair(c.Structure):
    _fields_ = [("type", _U32), ("id", _U32)]


class CarbonBackend:
    def __init__(self):
        self.installed = None
        self.active = {}

    def connect(self, emit, lost):
        self.emit = emit

    def _open(self):
        carbon = c.CDLL(find_library("Carbon") or "/System/Library/Frameworks/Carbon.framework/Carbon")

        def bind(name, result, *types):
            func = getattr(carbon, name)
            func.argtypes, func.restype = types, result
            return func

        self.target = bind("GetApplicationEventTarget", _VOID)()
        self.register_key = bind("RegisterEventHotKey", _STATUS, _U32, _U32, Pair, _VOID, _U32, c.POINTER(_VOID))
        self.unregister_key = bind("UnregisterEventHotKey", _STATUS, _VOID)
        self.param = bind("GetEventParameter", _STATUS, _VOID, _U32, _U32, _VOID, _U32, _VOID, _VOID)
        self.kind = bind("GetEventKind", _U32, _VOID)
        self.remove = bind("RemoveEventHandler", _STATUS, _VOID)
        install = bind("InstallEventHandler", _STATUS, _VOID, _HANDLER, _U32, c.POINTER(Pair), _VOID, c.POINTER(_VOID))
        keyboard = int.from_bytes(b"keyb", "big")
        events = (Pair * 2)(Pair(keyboard, 5), Pair(keyboard, 6))
        self.callback = _HANDLER(self._event)
        handler = _VOID()
        if install(self.target, self.callback, 2, events, None, c.byref(handler)):
            raise OSError("Cannot install the application hotkey handler")
        self.installed = handler

    def _event(self, handler, event, context):
        info = Pair()
        status = self.param(event, int.from_bytes(b"----", "big"), int.from_bytes(b"hkid", "big"),
                            None, c.sizeof(info), None, c.byref(info))
        if status or info.type != _SIGNATURE or info.id not in self.active:
            return -9874  # eventNotHandledErr
        _, modifiers, key = self.active[info.id]
        try:
            self.emit(info.id, modifiers, key, "Pressed" if self.kind(event) == 5 else "Released")
        except Exception:
            logging.getLogger(__name__).exception("Shortcut callback failed")
        return 0

    def register(self, token, modifiers, key):
        if self.installed is None:
            self._open()
        mask = sum(native for bit, native in ((8, 256), (4, 512), (1, 2048), (2, 4096)) if modifiers & bit)
        ref = _VOID()
        if self.register_key(_ANSI[key], mask, Pair(_SIGNATURE, token), self.target, 0, c.byref(ref)):
            raise OSError("Shortcut reserved or already registered")
        self.active[token] = ref, modifiers, key

    def unregister(self, token):
        if self.unregister_key(self.active[token][0]):
            raise OSError("Cannot release hotkey")
        self.active.pop(token)

    def close(self):
        if self.installed is not None:
            self.remove(self.installed)
            self.installed = None
            self.active.clear()
