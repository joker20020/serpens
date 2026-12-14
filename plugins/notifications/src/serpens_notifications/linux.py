"""Desktop-notification daemon client. IDs are valid for one unique bus owner."""

from html import escape
from pathlib import Path
import re
from threading import RLock
import time


_INTERFACE = "org.freedesktop.Notifications"
_PATH = "/org/freedesktop/Notifications"
_REASONS = {1: "expired", 2: "dismissed", 3: "closed"}


def select_backend(config, activate):
    from gi.repository import Gio, GLib
    name = config.identifier
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*){2,}", name):
        # Only packaged services with our own desktop identity can receive actions on cold start.
        service = Path(f"share/dbus-1/services/{name}.service")
        flatpak = Path("/.flatpak-info").is_file() and (Path("/app") / service).is_file()
        deb = config.root.parent == Path("/opt") / config.package_id and (Path("/usr") / service).is_file()
        if deb or flatpak:
            try:
                bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
                names, = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                       "ListNames", None, None, 0, 2000, None).unpack()
                if flatpak or "org.gtk.Notifications" in names:
                    return ApplicationNotifications(config, activate, Gio, GLib, bus, flatpak)
            except (GLib.Error, OSError):
                pass
    return Freedesktop(config, activate)


class ApplicationNotifications:
    """GApplication exports ActivateAction for GNOME and Flatpak post-exit delivery."""

    def __init__(self, config, activate, gio, glib, bus, flatpak):
        self.gio, self.glib = gio, glib
        self.bus = bus
        self.service = "org.freedesktop.portal.Desktop" if flatpak else "org.gtk.Notifications"
        self.app = gio.Application.new(config.identifier, gio.ApplicationFlags.FLAGS_NONE)
        self.action = gio.SimpleAction.new("notice", glib.VariantType.new("s"))
        self.handler = self.action.connect("activate", lambda _, arg: activate(arg.unpack()))
        self.app.add_action(self.action)
        if not self.app.register(None) or self.app.get_is_remote():
            self.close()
            raise OSError("Cannot own desktop notification service")

    def status(self):
        try:
            owner, = self.bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                        "NameHasOwner", self.glib.Variant("(s)", (self.service,)), None,
                                        0, 2000, None).unpack()
        except self.glib.Error:
            return "unsupported"
        return "unknown" if owner else "unsupported"

    @staticmethod
    def compose(title, body, image, launch, quiet):
        return title, body, image, launch

    def show(self, key, values, expires, quiet, callback, capacity):
        title, body, image, launch = values
        notice = self.gio.Notification.new(title)
        notice.set_body(body)
        if image:
            notice.set_icon(self.gio.FileIcon.new(self.gio.File.new_for_path(str(image))))
        if quiet:
            notice.set_priority(self.gio.NotificationPriority.LOW)
        if launch:
            notice.set_default_action_and_target_value("app.notice", self.glib.Variant("s", launch))
        self.app.send_notification(key, notice)

    def cancel(self, key):
        self.app.withdraw_notification(key)

    def close(self):
        self.action.disconnect(self.handler)
        self.app.remove_action("notice")
        self.app = None


class Freedesktop:
    def __init__(self, config, activate):
        from gi.repository import Gio, GLib

        self.gio, self.glib = Gio, GLib
        self.title = config.title or config.package_id
        self.package = config.package_id
        self.activate = activate
        self.lock = RLock()
        self.live = {}
        self.capabilities = set()
        self.proxy = None
        self.owner = None
        try:
            self.proxy = Gio.DBusProxy.new_for_bus_sync(
                Gio.BusType.SESSION, Gio.DBusProxyFlags.DO_NOT_LOAD_PROPERTIES, None,
                _INTERFACE, _PATH, _INTERFACE, None)
        except GLib.Error:
            return
        self.signal = self.proxy.connect("g-signal", self._signal)
        self.changed = self.proxy.connect("notify::g-name-owner", self._owner_changed)
        self._owner_changed()

    @staticmethod
    def compose(title, body, image, launch, quiet):
        return title, body, image, launch

    @property
    def supports_actions(self):
        return "actions" in self.capabilities

    def _owner_changed(self, *_):
        with self.lock:
            previous = self.owner
            self.owner = self.proxy.get_name_owner()
            if previous == self.owner:
                return
            invalidated = list(self.live.values())
            self.live.clear()
            self.capabilities.clear()
        for _, _, callback in invalidated:
            callback("server_restarted")

    def _call(self, method, parameters=None):
        if not self.owner:
            raise OSError("Notification daemon unavailable")
        try:
            return self.proxy.get_connection().call_sync(
                self.owner, _PATH, _INTERFACE, method, parameters, None, 0, 3000, None).unpack()
        except self.glib.Error as exc:
            remote = self.gio.DBusError.get_remote_error(exc)
            if remote and remote.endswith((".AccessDenied", ".NotAllowed")):
                raise PermissionError(remote) from exc
            raise OSError("Desktop notification service unavailable") from exc

    def status(self):
        with self.lock:
            try:
                capabilities, = self._call("GetCapabilities")
                self.capabilities = set(capabilities)
                # The protocol has no API for the user's delivery preferences.
                return "unknown"
            except PermissionError:
                return "denied"
            except OSError:
                return "unsupported"

    def _signal(self, proxy, sender, signal, params):
        if signal not in ("ActionInvoked", "NotificationClosed"):
            return
        native_id, data = params.unpack()
        with self.lock:
            if sender != self.owner:
                return
            for key, (number, launch, callback) in self.live.items():
                if number == native_id:
                    if signal == "NotificationClosed":
                        self.live.pop(key)
                    break
            else:
                return
        if signal == "NotificationClosed":
            callback(_REASONS.get(data, "unknown"))
        elif launch and data == "default":
            self.activate(launch)

    def show(self, key, content, expires, quiet, callback, capacity):
        title, body, image, launch = content
        with self.lock:
            if launch and not self.supports_actions:
                raise OSError("Server has no action support")
            if "body-markup" in self.capabilities:
                body = escape(body)
            icon = image.as_uri() if image else ""
            hints = {"desktop-entry": self.glib.Variant("s", self.package),
                     "suppress-sound": self.glib.Variant("b", quiet)}
            actions = ["default", title] if launch else []
            previous = self.live[key][0] if key in self.live else 0
            duration = max(1, int((expires - time.time()) * 1000))
            content = self.glib.Variant("(susssasa{sv}i)", (
                self.title, previous, icon, title, body, actions, hints, duration))
            number, = self._call("Notify", content)
            self.live[key] = number, launch, callback
            while len(self.live) > capacity:
                self.live.pop(next(iter(self.live)))

    def cancel(self, key):
        with self.lock:
            if key not in self.live:
                raise OSError("The originating daemon no longer owns this notification")
            self._call("CloseNotification", self.glib.Variant("(u)", (self.live[key][0],)))

    def close(self):
        with self.lock:
            if self.proxy is not None:
                self.proxy.disconnect(self.signal)
                self.proxy.disconnect(self.changed)
            self.live.clear()
            self.owner = None
            self.proxy = None
