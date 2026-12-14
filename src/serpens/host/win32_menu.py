"""Window-local native menus, popup menus and persistent notification area icons."""

import ctypes as c
from ctypes import wintypes as w
from dataclasses import dataclass
import re

from . import win32 as api, win32_tray as tray


def bind(name, result, *args):
    return api.api(api.user, name, result, *args)


_create = bind("CreateMenu", w.HMENU)
_set = bind("SetMenu", w.BOOL, w.HWND, w.HMENU)
_draw = bind("DrawMenuBar", w.BOOL, w.HWND)
_check = bind("CheckMenuItem", w.DWORD, w.HMENU, w.UINT, w.UINT)
_key = bind("GetKeyState", c.c_short, c.c_int)
_bitmap = bind("SetMenuItemBitmaps", w.BOOL, w.HMENU, w.UINT, w.UINT, w.HBITMAP, w.HBITMAP)
_delete = api.api(c.WinDLL("gdi32"), "DeleteObject", w.BOOL, w.HANDLE)


class IconInfo(c.Structure):
    _fields_ = [("icon", w.BOOL), ("x", w.DWORD), ("y", w.DWORD), ("mask", w.HBITMAP), ("color", w.HBITMAP)]


_info = bind("GetIconInfo", w.BOOL, w.HICON, c.POINTER(IconInfo))
_TRAY = 0x8002


def string(value, limit=128):
    if not isinstance(value, str) or not value or len(value) > limit or any(ord(ch) < 32 for ch in value):
        raise ValueError("Invalid menu or tray string")
    return value


def shortcut(text):
    parts = string(text).upper().split("+")
    key = parts.pop()
    if len(parts) != len(set(parts)) or set(parts) - {"CTRL", "ALT", "SHIFT"}:
        raise ValueError(text)
    if re.fullmatch("[A-Z0-9]", key) and parts:
        code = ord(key)
    elif re.fullmatch(r"F([1-9]|1[0-9]|2[0-4])", key):
        code = 111 + int(key[1:])
    else:
        raise ValueError(text)
    return code, tuple(name in parts for name in ("CTRL", "ALT", "SHIFT"))


class NativeMenu:
    def __init__(self, owner, items, bar=False):
        self.owner = owner
        self.actions = {}
        self.ids = set()
        self.shortcuts = {}
        self.bitmaps = []
        self.handle = _create() if bar else tray.create_popup_menu()
        if not self.handle:
            raise c.WinError()
        try:
            self.populate(self.handle, items, 0, True)
        except BaseException:
            self.close()
            raise

    def populate(self, handle, items, depth, enabled):
        if not isinstance(items, list) or depth > 6:
            raise ValueError("Invalid menu depth")
        for index, item in enumerate(items):
            if not isinstance(item, dict) or item.keys() - {
                    "id", "text", "enabled", "checked", "items", "separator", "accelerator", "icon"}:
                raise ValueError("Invalid menu item")
            key = string(item["id"])
            if key in self.ids or len(self.ids) >= 256:
                raise ValueError("Duplicate item or oversized menu")
            self.ids.add(key)
            if any(type(item[k]) is not bool for k in ("enabled", "checked", "separator") if k in item):
                raise ValueError("Invalid menu flag")
            active = enabled and item.get("enabled", True)
            flags = 0 if active else 1
            label = None
            code = 0
            child = None
            if item.get("separator"):
                flags = 0x800
            else:
                label = string(item["text"]).replace("&", "&&")
                if "items" in item:
                    child = tray.create_popup_menu()
                    if not child:
                        raise c.WinError()
                    flags |= 16
                    code = child
                else:
                    code = len(self.actions) + 1
                    self.actions[code] = (handle, key, active, item.get("checked"))
                    if item.get("checked"):
                        flags |= 8
                    if item.get("accelerator"):
                        accelerator = shortcut(item["accelerator"])
                        if accelerator in self.shortcuts:
                            raise ValueError("Duplicate accelerator")
                        self.shortcuts[accelerator] = code
                        label += "\t" + item["accelerator"]
            if not tray.append_menu(handle, flags, code, label):
                if child:
                    tray.destroy_menu(child)
                raise c.WinError()
            if child:
                self.populate(child, item["items"], depth + 1, active)
            if item.get("icon"):
                from .win32_desktop import icon_path
                icons = api.load_window_icons(icon_path(self.owner.window, item["icon"]))
                try:
                    data = IconInfo()
                    if not _info(icons[0], c.byref(data)):
                        raise c.WinError()
                    self.bitmaps.extend(bitmap for bitmap in (data.mask, data.color) if bitmap)
                    if not _bitmap(handle, index, 0x400, data.color, data.color):
                        raise c.WinError()
                finally:
                    for icon in icons:
                        api.destroy_icon(icon)

    def choose(self, code):
        if code not in self.actions:
            return False
        handle, key, enabled, checked = self.actions[code]
        if not enabled:
            return False
        if checked is not None:
            checked = not checked
            _check(handle, code, 8 if checked else 0)
            self.actions[code] = (handle, key, enabled, checked)
        self.owner.emit("serpens.menu.selected", {"id": key, "checked": checked})
        return True

    def popup(self, x=None, y=None):
        hwnd = self.owner.window.hwnd
        if x is None or y is None or (x, y) == (-1, -1):
            point = w.POINT()
            if not api.get_cursor(c.byref(point)):
                raise c.WinError()
            x, y = point.x, point.y
        tray.set_foreground(hwnd)
        code = tray.track_popup_menu(self.handle, tray.TPM_RIGHTBUTTON | tray.TPM_NONOTIFY | tray.TPM_RETURNCMD,
                                     x, y, 0, hwnd, None)
        tray.post_message(hwnd, 0, 0, 0)
        self.choose(code)

    def close(self, *, detached=True):
        if self.handle and detached:
            tray.destroy_menu(self.handle)
        self.handle = None
        for bitmap in self.bitmaps:
            _delete(bitmap)
        self.bitmaps.clear()


@dataclass
class Icon:
    value: dict
    data: tray.NotifyIconData
    menu: NativeMenu | None
    owned: tuple

    def free(self):
        if self.menu:
            self.menu.close()
        for icon in self.owned:
            api.destroy_icon(icon)


class Menus:
    def __init__(self, window):
        self.window = window
        self.bar = None
        self.icons = {}
        self.created = tray.register_message("TaskbarCreated")
        self.next_id = 2

    def emit(self, name, value):
        if self.window.ready:
            self.window.session.deliver(name, value)

    def targets(self):
        return [item.desktop.menus for item in tuple(self.window.app.windows.values())
                if item.alive and not item.is_menu and not getattr(item, "embedded", False)]

    def install(self, targets, items):
        """Build per-HWND copies. Windows destroys attached HMENUs with their HWND."""
        attached = []
        try:
            for target in targets:
                menu = NativeMenu(self, items, True) if items is not None else None
                if not _set(target.window.hwnd, menu.handle if menu else None):
                    if menu:
                        menu.close()
                    raise c.WinError()
                attached.append((target, menu))
        except BaseException:
            for target, menu in reversed(attached):
                restored = _set(target.window.hwnd, target.bar.handle if target.bar else None)
                if menu:
                    menu.close(detached=restored)
            raise
        for target, menu in attached:
            if target.bar:
                target.bar.close()
            target.bar = menu
            _draw(target.window.hwnd)

    def inherit(self):
        parent = getattr(self.window.app, "application_menu", None)
        if parent and not self.window.is_menu and not getattr(self.window, "embedded", False):
            owner, items = parent
            owner.install([self], items)

    def detach(self):
        if self.bar:
            detached = self.window.alive and _set(self.window.hwnd, None)
            self.bar.close(detached=detached)
            self.bar = None
            if detached:
                _draw(self.window.hwnd)

    def reset(self):
        app = self.window.app
        if getattr(app, "application_menu", (None,))[0] is self:
            del app.application_menu
            for target in self.targets():
                if target.bar and target.bar.owner is self:
                    target.detach()
        if self.window.closed or self.bar and self.bar.owner is self:
            self.detach()
        for icon in self.icons.values():
            if icon.value["visible"]:
                tray.notify_icon(tray.NIM_DELETE, c.byref(icon.data))
            icon.free()
        self.icons.clear()

    def accelerate(self, msg):
        if self.bar and api.foreground_window() == self.window.hwnd:
            modifiers = tuple(bool(_key(key) & 0x8000) for key in (17, 18, 16))
            code = self.bar.shortcuts.get((msg.wParam, modifiers))
            return self.bar.choose(code)
        return False

    def message(self, msg, wp, lp):
        if msg == 0x111 and self.bar and not lp:  # WM_COMMAND
            return self.bar.choose(wp & 0xffff)
        if msg == self.created:
            for icon in self.icons.values():
                if icon.value["visible"]:
                    self.add(icon.data)
        if msg != _TRAY:
            return False
        icon = next((item for item in self.icons.values() if item.data.id == (lp >> 16) & 0xffff), None)
        if icon and icon.value["visible"]:
            x, y = c.c_short(wp & 0xffff).value, c.c_short(wp >> 16).value
            kind = {0x200: "move", 0x203: "double-click", 0x400: "left", 0x401: "keyboard", 0x7b: "right",
                    0x405: "enter", 0x406: "leave", 0x208: "middle"}.get(lp & 0xffff)
            if kind:
                self.emit("serpens.tray.event", {"id": icon.value["id"], "kind": kind, "x": x, "y": y})
                if icon.menu and ((kind == "right" and icon.value["right"])
                                  or (kind in {"keyboard", "left"} and icon.value["left"])):
                    icon.menu.popup(x, y)
        return True

    @staticmethod
    def add(data):
        if not tray.notify_icon(tray.NIM_ADD, c.byref(data)):
            raise c.WinError()
        if not tray.notify_icon(tray.NIM_SETVERSION, c.byref(data)):
            tray.notify_icon(tray.NIM_DELETE, c.byref(data))
            raise c.WinError()

    def control(self, channel, action, value):
        if channel == "menu-api":
            if action in {"windows-menu", "help-menu"}:
                raise NotImplementedError
            if action == "popup":
                from serpens.desktop import pair
                point = pair(value["position"]) if value.get("position") else ()
                menu = NativeMenu(self, value["items"])
                try:
                    menu.popup(*point)
                finally:
                    menu.close()
            elif action in {"install", "remove", "install-app", "remove-app"}:
                app = self.window.app
                if self.window.is_menu or getattr(self.window, "embedded", False):
                    raise ValueError("Menu bars require a top-level application window")
                if action == "install-app":
                    self.install(self.targets(), value["items"])
                    app.application_menu = self, value["items"]
                elif action == "remove-app":
                    if getattr(app, "application_menu", (None,))[0] is self:
                        self.install([target for target in self.targets()
                                      if target.bar and target.bar.owner is self], None)
                        del app.application_menu
                elif action == "install":
                    self.install([self], value["items"])
                else:
                    self.install([self], None)
            else:
                raise ValueError(action)
            return True
        key = string(value["id"])
        previous = self.icons.get(key)
        if action == "get":
            return previous.value if previous else None
        if action == "remove":
            if not previous:
                return False
            if previous.value["visible"]:
                tray.notify_icon(tray.NIM_DELETE, c.byref(previous.data))
            previous.free()
            del self.icons[key]
            return True
        if action == "popup" and previous and previous.menu:
            previous.menu.popup()
            return True
        if action not in {"create", "update"} or (action == "create") == bool(previous):
            raise ValueError(action)
        if not previous and (len(self.icons) >= 16 or self.next_id > 0xffff):
            raise ValueError("Tray limit exceeded")
        opts = {"visible": True, "right": True, "left": False, "tooltip": key, "icon": None, "items": []}
        if previous:
            opts.update(previous.value)
        if value.keys() & {"nativeIcon", "template", "tempDir", "title"}:
            raise NotImplementedError
        if value.keys() - (opts.keys() | {"id"}):
            raise ValueError("Invalid tray properties")
        opts.update(value)
        if any(type(opts[k]) is not bool for k in ("left", "right", "visible")):
            raise ValueError("Invalid tray option")
        tip = string(opts["tooltip"], 127)
        if len(tip.encode("utf-16-le")) > 254:
            raise ValueError("Long tray tooltip")
        from .win32_desktop import icon_path
        owned = api.load_window_icons(icon_path(self.window, opts["icon"])) if opts["icon"] else ()
        try:
            icon = (owned or self.window.app.window_icons or (tray.load_icon(None, 32512),))[0]
            data = tray.NotifyIconData(size=c.sizeof(tray.NotifyIconData), hwnd=self.window.hwnd,
                                       id=previous.data.id if previous else self.next_id, flags=0x87,
                                       message=_TRAY, tip=tip, icon=icon, version=4)
            menu = NativeMenu(self, opts["items"]) if opts["items"] else None
        except BaseException:
            for handle in owned:
                api.destroy_icon(handle)
            raise
        entry = Icon(opts, data, menu, owned)
        try:
            if previous and previous.value["visible"]:
                operation = 1 if opts["visible"] else tray.NIM_DELETE
                if not tray.notify_icon(operation, c.byref(data)):
                    raise c.WinError()
            elif opts["visible"]:
                self.add(data)
        except BaseException:
            entry.free()
            raise
        if previous:
            previous.free()
        else:
            self.next_id += 1
        self.icons[key] = entry
        return True
