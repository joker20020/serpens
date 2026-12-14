"""X11 passive grabs and the user-mediated GlobalShortcuts desktop portal."""

from itertools import combinations
from uuid import uuid4


def select_backend():
    from serpens.host.linux import _desktop, _load_gtk
    Gdk, Gio, GLib, Gtk, *_ = _load_gtk()
    if Gtk.init_check() and _desktop(Gdk) == "x11":
        return X11(GLib)
    return Portal(Gio, GLib)


def _symbol(key):
    if 112 <= key <= 122:
        return f"F{key-111}"
    return {32: "space", 13: "Return"}.get(key, chr(key).lower())


def _trigger(modifiers, key):
    names = [name for bit, name in ((2, "CTRL"), (1, "ALT"), (4, "SHIFT")) if modifiers & bit]
    return "+".join([*names, _symbol(key)])


def _lock_masks(modifiers, lock_codes):
    masks = [1 << index for index, codes in enumerate(modifiers) if set(codes) & lock_codes]
    return {sum(combo) for length in range(len(masks) + 1) for combo in combinations(masks, length)}


class X11:
    def __init__(self, glib):
        self.glib = glib
        self.display = None
        self.active = {}
        self.down = {}

    def connect(self, emit, lost):
        self.emit, self.lost = emit, lost

    def _open(self):
        from Xlib import XK, display
        self.display = display.Display()
        self.root = self.display.screen().root
        lock_keys = {self.display.keysym_to_keycode(XK.string_to_keysym(name))
                     for name in ("Caps_Lock", "Num_Lock", "Scroll_Lock")} - {0}
        self.locks = _lock_masks(self.display.get_modifier_mapping(), lock_keys)
        self.watch = self.glib.io_add_watch(self.display.fileno(), self.glib.PRIORITY_DEFAULT,
                                            self.glib.IO_IN | self.glib.IO_HUP | self.glib.IO_ERR, self._ready)

    def register(self, token, modifiers, key):
        from Xlib import X, XK, error
        try:
            if self.display is None:
                self._open()
            code = self.display.keysym_to_keycode(XK.string_to_keysym(_symbol(key)))
            if not code:
                raise OSError("No X11 keycode for this layout")
            base = sum(native for bit, native in ((1, X.Mod1Mask), (2, X.ControlMask), (4, X.ShiftMask))
                       if modifiers & bit)
            masks = {base | lock for lock in self.locks}
            if any(other == code and masks & taken for other, taken, _, _ in self.active.values()):
                raise OSError("Duplicate X11 grab")
            failures = []
            for mask in masks:
                self.root.grab_key(code, mask, False, X.GrabModeAsync, X.GrabModeAsync,
                                   onerror=lambda err, request: failures.append(err) or True)
            self.display.sync()
            if failures:
                for mask in masks:
                    self.root.ungrab_key(code, mask)
                self.display.sync()
                raise OSError("X11 shortcut already in use")
            self.active[token] = code, masks, modifiers, key
        except (error.XError, error.DisplayError) as exc:
            raise OSError("X11 registration unavailable") from exc

    def unregister(self, token):
        code, masks, _, _ = self.active.pop(token)
        for mask in masks:
            self.root.ungrab_key(code, mask)
        self.display.flush()
        if self.down.get(code) == token:
            self.down.pop(code)

    def _ready(self, source, condition):
        from Xlib import X
        if condition & (self.glib.IO_HUP | self.glib.IO_ERR):
            for token in self.active:
                self.lost(token)
            self.active.clear()
            self.down.clear()
            self.display = None
            return False
        while self.display.pending_events():
            event = self.display.next_event()
            if event.type == X.KeyPress and event.detail not in self.down:
                for token, (code, masks, mods, key) in self.active.items():
                    if code == event.detail and event.state & 0xff in masks:
                        self.down[code] = token
                        self.emit(token, mods, key)
                        break
            elif event.type == X.KeyRelease:
                token = self.down.pop(event.detail, None)
                if token in self.active:
                    self.emit(token, *self.active[token][2:], "Released")
        return True

    def close(self):
        if self.display is not None:
            self.glib.source_remove(self.watch)
            self.display.close()
            self.display = None


_SERVICE = "org.freedesktop.portal.Desktop"
_ROOT = "/org/freedesktop/portal/desktop"
_INTERFACE = "org.freedesktop.portal.GlobalShortcuts"
_SESSION = "org.freedesktop.portal.Session"
_REQUEST = "org.freedesktop.portal.Request"


class Portal:
    """One session per action permits independent revoke and rollback."""

    def __init__(self, gio, glib):
        self.gio, self.glib = gio, glib
        self.bus = None
        self.active = {}
        self.subscriptions = []

    def connect(self, emit, lost):
        self.emit, self.lost = emit, lost

    def _subscribe(self, iface, signal, path, callback):
        return self.bus.signal_subscribe(_SERVICE, iface, signal, path, None,
                                         self.gio.DBusSignalFlags.NONE, callback)

    def _request(self, name, signature, *args, session=False):
        request_id = "r" + uuid4().hex
        string = lambda text: self.glib.Variant("s", text)
        options = {"handle_token": string(request_id)}
        if session:
            options["session_handle_token"] = string("s" + uuid4().hex)
        sender = self.bus.get_unique_name()[1:].replace(".", "_")
        path = f"{_ROOT}/request/{sender}/{request_id}"
        loop = self.glib.MainLoop()
        received = []

        def response(bus, owner, object_path, interface, signal, params, *_):
            received.append(params.unpack())
            loop.quit()

        listener = self._subscribe(_REQUEST, "Response", path, response)
        try:
            handle, = self.bus.call_sync(_SERVICE, _ROOT, _INTERFACE, name,
                                         self.glib.Variant(signature, (*args, options)), None, 0, 3000, None).unpack()
            if handle != path:
                raise OSError("Unexpected portal response handle")
            timeout = self.glib.timeout_add_seconds(30, lambda: loop.quit() or False)
            loop.run()
            if not received:
                self.bus.call_sync(_SERVICE, path, _REQUEST, "Close", None, None, 0, 2000, None)
                raise TimeoutError("GlobalShortcuts portal timed out")
            self.glib.source_remove(timeout)
            status, data = received[0]
            if status == 1:
                raise PermissionError("Shortcut consent declined")
            if status:
                raise OSError("Portal rejected shortcut request")
            return data
        finally:
            self.bus.signal_unsubscribe(listener)

    def register(self, token, modifiers, key):
        try:
            if self.bus is None:
                self.bus = self.gio.bus_get_sync(self.gio.BusType.SESSION, None)
                self.subscriptions.append(self._subscribe(_INTERFACE, None, _ROOT, self._signal))
                self.subscriptions.append(self._subscribe(_SESSION, "Closed", None, self._closed))
                self.subscriptions.append(self.gio.bus_watch_name_on_connection(
                    self.bus, _SERVICE, 0, None, self._unavailable))
            path = self._request("CreateSession", "(a{sv})", session=True)["session_handle"]
            preferred = _trigger(modifiers, key)
            name = f"serpens_{modifiers}_{key}"
            properties = {field: self.glib.Variant("s", value)
                          for field, value in (("description", preferred), ("preferred_trigger", preferred))}
            try:
                bound = self._request("BindShortcuts", "(oa(sa{sv})sa{sv})", path, [(name, properties)], "")
                actual = dict(bound["shortcuts"]).get(name, {}).get("trigger_description")
                if not actual:
                    raise PermissionError("Shortcut not granted")
                self.active[token] = path, name, modifiers, key, actual
            except Exception:
                self._release(path)
                raise
        except (self.glib.Error, KeyError) as exc:
            raise OSError("GlobalShortcuts portal unavailable") from exc

    def _signal(self, bus, sender, path, iface, signal, params, *_):
        if signal not in ("Activated", "Deactivated", "ShortcutsChanged"):
            return
        session, arg, *_ = params.unpack()
        for token, entry in tuple(self.active.items()):
            owner, name, modifiers, key, actual = entry
            if session != owner:
                continue
            if signal == "ShortcutsChanged":
                trigger = dict(arg).get(name, {}).get("trigger_description")
                if trigger:
                    self.active[token] = owner, name, modifiers, key, trigger
                else:
                    self.active.pop(token)
                    self.lost(token)
                    self._release(owner)
            elif arg == name:
                self.emit(token, modifiers, key, "Pressed" if signal == "Activated" else "Released", actual)

    def _unavailable(self, *args):
        for token in list(self.active):
            self.lost(token)
        self.active.clear()

    def _closed(self, bus, sender, path, *args):
        for token, entry in list(self.active.items()):
            if path == entry[0]:
                self.active.pop(token)
                self.lost(token)

    def _release(self, path):
        self.bus.call_sync(_SERVICE, path, _SESSION, "Close", None, None, 0, 2000, None)

    def unregister(self, token):
        try:
            self._release(self.active[token][0])
        except self.glib.Error as exc:
            raise OSError("Portal session could not close") from exc
        self.active.pop(token, None)

    def close(self):
        if self.bus is not None:
            for listener in self.subscriptions[:2]:
                self.bus.signal_unsubscribe(listener)
            if len(self.subscriptions) == 3:
                self.gio.bus_unwatch_name(self.subscriptions[2])
            self.bus = None
