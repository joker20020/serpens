"""Notification-area behavior for an opt-in Win32 host window."""

import ctypes as c
from ctypes import wintypes as w

from .win32 import P, PTR, W, WIN, api, show_window, user


WM_NCDESTROY = 0x0082
WM_SHOWWINDOW = 0x0018
WM_SYSCOMMAND = 0x0112
WM_CONTEXTMENU = 0x007B
SC_MINIMIZE = 0xF020
SC_RESTORE = 0xF120
TRAY_CALLBACK = 0x8001  # WM_APP + 1
NIN_SELECT = 0x0400  # WM_USER
NIN_KEYSELECT = 0x0401
ICON_ID = 1
MENU_OPEN = 1
MENU_EXIT = 2
NIM_ADD = 0
NIM_DELETE = 2
NIM_SETFOCUS = 3
NIM_SETVERSION = 4
NOTIFYICON_VERSION_4 = 4
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
SW_SHOW = 5
TPM_RIGHTBUTTON = 0x0002
TPM_NONOTIFY = 0x0080
TPM_RETURNCMD = 0x0100


class NotifyIconData(c.Structure):
    _fields_ = [
        ("size", w.DWORD), ("hwnd", w.HWND), ("id", w.UINT), ("flags", w.UINT),
        ("message", w.UINT), ("icon", w.HICON), ("tip", w.WCHAR * 128),
        ("state", w.DWORD), ("state_mask", w.DWORD), ("info", w.WCHAR * 256),
        ("version", w.UINT), ("info_title", w.WCHAR * 64), ("info_flags", w.DWORD),
        ("guid", c.c_byte * 16), ("balloon_icon", w.HICON),
    ]


_SUBCLASS = WIN(c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM, c.c_size_t, c.c_size_t)
_controls = c.WinDLL("comctl32")
_shell = c.WinDLL("shell32")
_set_subclass = api(_controls, "SetWindowSubclass", w.BOOL, w.HWND, _SUBCLASS, c.c_size_t, c.c_size_t)
_remove_subclass = api(_controls, "RemoveWindowSubclass", w.BOOL, w.HWND, _SUBCLASS, c.c_size_t)
_default_subclass = api(_controls, "DefSubclassProc", c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
notify_icon = api(_shell, "Shell_NotifyIconW", w.BOOL, w.DWORD, PTR(NotifyIconData))
register_message = api(user, "RegisterWindowMessageW", w.UINT, W)
load_icon = api(user, "LoadIconW", w.HICON, w.HINSTANCE, P)
set_foreground = api(user, "SetForegroundWindow", w.BOOL, w.HWND)
create_popup_menu = api(user, "CreatePopupMenu", w.HMENU)
append_menu = api(user, "AppendMenuW", w.BOOL, w.HMENU, w.UINT, c.c_size_t, W)
track_popup_menu = api(user, "TrackPopupMenu", w.BOOL, w.HMENU, w.UINT, c.c_int, c.c_int,
                       c.c_int, w.HWND, P)
destroy_menu = api(user, "DestroyMenu", w.BOOL, w.HMENU)
post_message = api(user, "PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)


class TrayWindow:
    def __init__(self, hwnd, title, icon, menu, popup):
        self.hwnd = hwnd
        self.menu = menu
        self.popup = popup
        self.taskbar_created = register_message("TaskbarCreated")
        self.icon = NotifyIconData(
            size=c.sizeof(NotifyIconData), hwnd=hwnd, id=ICON_ID,
            flags=0x87,  # NIF_MESSAGE | NIF_ICON | NIF_TIP | NIF_SHOWTIP
            message=TRAY_CALLBACK, icon=icon or load_icon(None, 32512),  # shared IDI_APPLICATION
            tip=title.encode("utf-16-le")[:254].decode("utf-16-le", errors="ignore"),
            version=NOTIFYICON_VERSION_4,
        )
        self.hidden = False
        self.callback = _SUBCLASS(self.window_proc)
        self.attached = bool(self.icon.icon and self.taskbar_created and _set_subclass(hwnd, self.callback, 0, 0))

    def _add_icon(self):
        if not notify_icon(NIM_ADD, c.byref(self.icon)):
            return False
        if notify_icon(NIM_SETVERSION, c.byref(self.icon)):
            return True
        notify_icon(NIM_DELETE, c.byref(self.icon))
        return False

    def _remove_icon(self):
        if self.hidden:
            self.hidden = False
            notify_icon(NIM_DELETE, c.byref(self.icon))

    def restore(self, *, focus=True):
        self._remove_icon()
        # The minimize command was intercepted, preserving any maximized state.
        show_window(self.hwnd, SW_SHOW if focus else SW_SHOWNOACTIVATE)
        if focus:
            set_foreground(self.hwnd)

    def _show_menu(self, x, y):
        if self.popup(x, y):
            return
        menu = create_popup_menu()
        if not menu:
            return
        try:
            for item_id, (label, _) in enumerate(self.menu, 1):
                if not append_menu(menu, 0, item_id, label.replace("&", "&&")):
                    return
            set_foreground(self.hwnd)
            choice = track_popup_menu(menu, TPM_RIGHTBUTTON | TPM_NONOTIFY | TPM_RETURNCMD,
                                      x, y, 0, self.hwnd, None)
            post_message(self.hwnd, 0, 0, 0)  # WM_NULL releases the menu's foreground state.
        finally:
            destroy_menu(menu)
        if 1 <= choice <= len(self.menu):
            self.menu[choice - 1][1]()
        elif self.hidden:
            notify_icon(NIM_SETFOCUS, c.byref(self.icon))

    def window_proc(self, hwnd, message, wparam, lparam, _id, _data):
        if message == WM_NCDESTROY:
            self.close()
        elif message == WM_SYSCOMMAND and wparam & 0xfff0 == SC_MINIMIZE:
            if self.hidden or self._add_icon():
                self.hidden = True
                show_window(hwnd, SW_HIDE)
                return 0
        elif self.hidden:
            if message == self.taskbar_created:
                if not self._add_icon():
                    self.restore(focus=False)
            elif message == WM_SHOWWINDOW and wparam:
                self._remove_icon()
            elif message == WM_SYSCOMMAND and wparam & 0xfff0 == SC_RESTORE:
                self.restore()
                return 0
            elif message == TRAY_CALLBACK and (lparam >> 16) & 0xffff == ICON_ID:
                event = lparam & 0xffff
                if event in (NIN_SELECT, NIN_KEYSELECT):
                    self.restore()
                elif event == WM_CONTEXTMENU:
                    self._show_menu(c.c_short(wparam & 0xffff).value, c.c_short(wparam >> 16).value)
                return 0
        return _default_subclass(hwnd, message, wparam, lparam)

    def close(self):
        self._remove_icon()
        if self.attached:
            self.attached = False
            _remove_subclass(self.hwnd, self.callback, 0)
