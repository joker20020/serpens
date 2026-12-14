"""File-only OLE drop target. Leave browser drop handling alone unless explicitly authorized."""

import ctypes as c
from ctypes import wintypes as w
import logging
import uuid

from . import win32 as api
from .win32 import P, PTR, WIN, HRESULT
from serpens.ipc.authority import Peer


class Format(c.Structure):
    _fields_ = [("format", w.WORD), ("device", P), ("aspect", w.DWORD), ("index", w.LONG), ("type", w.DWORD)]


class Medium(c.Structure):
    _fields_ = [("type", w.DWORD), ("handle", P), ("release", P)]


_ole = c.WinDLL("ole32")
_init = api.api(_ole, "OleInitialize", HRESULT, P)
_done = api.api(_ole, "OleUninitialize", None)
_register = api.api(_ole, "RegisterDragDrop", HRESULT, w.HWND, P)
_revoke = api.api(_ole, "RevokeDragDrop", HRESULT, w.HWND)
_release = api.api(_ole, "ReleaseStgMedium", None, PTR(Medium))
_client = api.api(api.user, "ScreenToClient", w.BOOL, w.HWND, PTR(w.POINT))


def attach(window):
    peer = Peer(window.label, "windows", "app")
    if not any(window.app.authority.allows(peer, "serpens:system-listen", "tauri://drag-" + name)
               for name in ("enter", "over", "drop", "leave")):
        return None
    controller = api.query(window.controller, "97d418d5-a426-4e49-a151-e1a10f327d9e")
    try:
        api.call(controller, 37, (w.BOOL,), False)
        try:
            return DropTarget(window)
        except BaseException:
            api.call(controller, 37, (w.BOOL,), True)
            raise
    finally:
        api.release(controller)


def paths(data):
    from .win32_desktop import files

    fmt = Format(15, None, 1, -1, 1)  # CF_HDROP, DVASPECT_CONTENT, TYMED_HGLOBAL
    medium = Medium()
    status = api.method(data, 3, HRESULT, (PTR(Format), PTR(Medium)), c.byref(fmt), c.byref(medium))
    if status < 0:
        return []
    try:
        return files(medium.handle) if medium.type == 1 and medium.handle else []
    finally:
        _release(c.byref(medium))


class DropTarget:
    def __init__(self, window):
        self.window = window
        self.references = 1
        self.names = []
        self.attached = False
        interfaces = {uuid.UUID(value).bytes_le for value in (
            "00000000-0000-0000-C000-000000000046", "00000122-0000-0000-C000-000000000046")}

        @WIN(HRESULT, P, P, PTR(P))
        def query(pointer, iid, result):
            result[0] = None
            if c.string_at(iid, 16) not in interfaces:
                return -2147467262
            result[0] = pointer
            self.references += 1
            return 0

        @WIN(w.ULONG, P)
        def retain(_):
            self.references += 1
            return self.references

        @WIN(w.ULONG, P)
        def release(_):
            self.references -= 1
            return self.references

        def deliver(kind, pt, effect, data=None):
            try:
                if data:
                    self.names = paths(data)
                if not self.names or not window.ready:
                    effect[0] = 0
                    return 0
                _client(window.hwnd, c.byref(pt))
                payload = {"position": {"x": pt.x, "y": pt.y}}
                if kind != "over":
                    payload["paths"] = self.names
                delivered = window.session.system_event("drag-" + kind, payload)
                effect[0] &= int(bool(delivered or kind != "drop"))  # DROPEFFECT_COPY only
                if kind == "drop":
                    self.names = []
                return 0
            except Exception:
                effect[0] = 0
                logging.getLogger(__name__).exception("File drop failed")
                return -2147467259

        @WIN(HRESULT, P, P, w.DWORD, w.POINT, PTR(w.DWORD))
        def enter(_, data, flags, point, effect):
            return deliver("enter", point, effect, data)

        @WIN(HRESULT, P, w.DWORD, w.POINT, PTR(w.DWORD))
        def over(_, flags, point, effect):
            return deliver("over", point, effect)

        @WIN(HRESULT, P)
        def leave(_):
            if self.names:
                self.names = []
                window.desktop.event("drag-leave", {})
            return 0

        @WIN(HRESULT, P, P, w.DWORD, w.POINT, PTR(w.DWORD))
        def drop(_, data, flags, point, effect):
            return deliver("drop", point, effect, data)

        self.callbacks = query, retain, release, enter, over, leave, drop
        self.vtable = (P * 7)(*(c.cast(fn, P) for fn in self.callbacks))
        self.instance = c.cast(self.vtable, P)
        api.check(_init(None))
        try:
            api.check(_register(window.hwnd, c.byref(self.instance)))
            self.attached = True
        except BaseException:
            _done()
            raise

    def close(self):
        if self.attached:
            self.attached = False
            _revoke(self.window.hwnd)
            _done()
