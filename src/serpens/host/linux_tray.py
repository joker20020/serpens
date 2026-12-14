"""KDE StatusNotifierItem and its D-Bus menu."""

from itertools import count
import os


_WATCHER = "org.kde.StatusNotifierWatcher"
_WATCHER_PATH = "/StatusNotifierWatcher"
_ITEM_PATH = "/StatusNotifierItem"
_MENU_PATH = "/MenuBar"
_DBUS = "org.freedesktop.DBus"
_PROPERTIES = f"{_DBUS}.Properties"
_instances = count(1)

_ITEM = """
<node>
  <interface name="org.kde.StatusNotifierItem">
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="WindowId" type="i" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="IconPixmap" type="a(iiay)" access="read"/>
    <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
    <property name="Menu" type="o" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <method name="Activate"><arg type="i"/><arg type="i"/></method>
    <method name="SecondaryActivate"><arg type="i"/><arg type="i"/></method>
    <method name="ContextMenu"><arg type="i"/><arg type="i"/></method>
  </interface>
</node>
"""

_MENU = """
<node>
  <interface name="com.canonical.dbusmenu">
    <property name="Version" type="u" access="read"/>
    <property name="TextDirection" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconThemePath" type="as" access="read"/>
    <method name="GetLayout">
      <arg type="i"/><arg type="i"/><arg type="as"/>
      <arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg type="ai"/><arg type="as"/><arg type="a(ia{sv})" direction="out"/>
    </method>
    <method name="GetProperty"><arg type="i"/><arg type="s"/><arg type="v" direction="out"/></method>
    <method name="AboutToShow"><arg type="i"/><arg type="b" direction="out"/></method>
    <method name="Event"><arg type="i"/><arg type="s"/><arg type="v"/><arg type="u"/></method>
    <method name="EventGroup"><arg type="a(isvu)"/><arg type="ai" direction="out"/></method>
  </interface>
</node>
"""


def _icon_pixmap(GLib, filename):
    if filename is None:
        return []
    import gi

    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf

    try:
        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(filename), 32, 32, True)
    except GLib.Error:
        return []
    width, height = pixbuf.get_width(), pixbuf.get_height()
    channels, stride = pixbuf.get_n_channels(), pixbuf.get_rowstride()
    pixels = pixbuf.get_pixels()
    argb = bytearray()
    for row in range(height):
        for offset in range(row * stride, row * stride + width * channels, channels):
            r, g, b = pixels[offset:offset + 3]
            argb.extend((pixels[offset + 3] if channels == 4 else 255, r, g, b))
    return [(width, height, bytes(argb))]


class StatusNotifierItem:
    """Own one registration on a private connection, released when the window returns."""

    def __init__(self, Gio, GLib, app_id, title, icon, *, hide, unavailable, restore, menu, popup, timeout_ms):
        self.timeout_ms = timeout_ms
        self.Gio, self.GLib = Gio, GLib
        self.hide, self.unavailable, self.restore = hide, unavailable, restore
        self.popup = popup
        self.actions = {index: action for index, (_, action) in enumerate(menu, 1)}
        self.name = f"org.kde.StatusNotifierItem-{os.getpid()}-{next(_instances)}"
        self.cancel = Gio.Cancellable.new()
        self.connection = self.watcher = self.owner = None
        self.watcher_signals = []
        self.closed_id = self.timeout = 0
        self.exports = []
        self.closed = self.active = False
        variant = GLib.Variant
        pixmaps = _icon_pixmap(GLib, icon)
        icon_name = "" if pixmaps else "application-x-executable"
        self.item_properties = {
            "Category": variant("s", "ApplicationStatus"), "Id": variant("s", app_id),
            "Title": variant("s", title), "Status": variant("s", "Active"),
            "WindowId": variant("i", 0), "IconName": variant("s", icon_name),
            "IconPixmap": variant("a(iiay)", pixmaps), "Menu": variant("o", _MENU_PATH),
            "ToolTip": variant("(sa(iiay)ss)", (icon_name, pixmaps, title, "")),
            "ItemIsMenu": variant("b", False),
        }
        self.menu_properties = {
            "Version": variant("u", 3), "TextDirection": variant("s", "ltr"),
            "Status": variant("s", "normal"), "IconThemePath": variant("as", []),
        }
        self.menu_items = {
            0: {"children-display": variant("s", "submenu")},
            **{index: {"label": variant("s", label)} for index, (label, _) in enumerate(menu, 1)},
        }

    def start(self):
        try:
            address = self.Gio.dbus_address_get_for_bus_sync(self.Gio.BusType.SESSION, None)
        except self.GLib.Error:
            self.fail()
            return
        self.timeout = self.GLib.timeout_add(self.timeout_ms, self.expire)
        flags = self.Gio.DBusConnectionFlags
        self.Gio.DBusConnection.new_for_address(
            address, flags.AUTHENTICATION_CLIENT | flags.MESSAGE_BUS_CONNECTION,
            None, self.cancel, self.connected, None,
        )

    def connected(self, _source, result, *_):
        try:
            connection = self.Gio.DBusConnection.new_for_address_finish(result)
        except self.GLib.Error:
            self.fail()
            return
        if self.closed:
            connection.close(None, None)
            return
        self.connection = connection
        self.closed_id = connection.connect("closed", self.fail)
        self.Gio.DBusProxy.new(
            connection, self.Gio.DBusProxyFlags.DO_NOT_AUTO_START, None, _WATCHER, _WATCHER_PATH,
            _WATCHER, self.cancel, self.watcher_ready, None,
        )

    def watcher_ready(self, _source, result, *_):
        if self.closed:
            return
        try:
            watcher = self.Gio.DBusProxy.new_finish(result)
        except self.GLib.Error:
            self.fail()
            return
        self.watcher = watcher
        self.owner = watcher.get_name_owner()
        if not self.owner or not self.has_host():
            self.fail()
            return
        self.watcher_signals = [
            watcher.connect("notify::g-name-owner", self.watcher_changed),
            watcher.connect("g-properties-changed", self.watcher_changed),
            watcher.connect("g-signal", self.watcher_signal),
        ]
        self.call(_DBUS, "/org/freedesktop/DBus", _DBUS, "RequestName", "(su)",
                  (self.name, 4), "(u)", self.name_acquired)

    def has_host(self):
        registered = self.watcher.get_cached_property("IsStatusNotifierHostRegistered")
        return registered is not None and registered.unpack() is True

    def watcher_changed(self, *_):
        if self.watcher.get_name_owner() != self.owner or not self.has_host():
            self.fail()

    def watcher_signal(self, _watcher, _sender, name, *_):
        if name == "StatusNotifierHostUnregistered":
            self.call(self.owner, _WATCHER_PATH, _PROPERTIES, "Get", "(ss)",
                      (_WATCHER, "IsStatusNotifierHostRegistered"), "(v)", self.host_checked)

    def host_checked(self, response):
        if response.unpack() != (True,):
            self.fail()

    def call(self, destination, path, interface, method, signature, args, reply_type, finished):
        def completed(connection, result, *_):
            if self.closed:
                return
            try:
                response = connection.call_finish(result)
            except self.GLib.Error:
                self.fail()
                return
            finished(response)

        self.connection.call(
            destination, path, interface, method, self.GLib.Variant(signature, args),
            self.GLib.VariantType.new(reply_type), self.Gio.DBusCallFlags.NO_AUTO_START,
            self.timeout_ms, self.cancel, completed, None,
        )

    def name_acquired(self, response):
        if response.unpack() != (1,):
            self.fail()
            return
        try:
            self.export(_ITEM_PATH, _ITEM, self.item_method, self.item_properties)
            self.export(_MENU_PATH, _MENU, self.menu_method, self.menu_properties)
        except self.GLib.Error:
            self.fail()
            return
        self.call(self.owner, _WATCHER_PATH, _WATCHER, "RegisterStatusNotifierItem", "(s)",
                  (self.name,), "()", self.registered)

    def export(self, path, xml, method, properties):
        node = self.Gio.DBusNodeInfo.new_for_xml(xml)
        self.exports.append(self.connection.register_object(
            path, node.interfaces[0], method, lambda *args: properties.get(args[-1]), None,
        ))

    def registered(self, _response):
        if self.timeout:
            self.GLib.source_remove(self.timeout)
            self.timeout = 0
        self.active = True
        self.hide()

    def item_method(self, _bus, _sender, _path, _interface, method, _params, invocation):
        invocation.return_value(None)
        if self.active and getattr(self, "on_click", None):
            self.after_reply(lambda: self.on_click(method, *_params.unpack()))
        elif self.active and method in ("Activate", "SecondaryActivate"):
            self.after_reply(self.restore)
        elif self.active and method == "ContextMenu":
            self.after_reply(self.popup)

    def selected_properties(self, item_id, names):
        return {name: value for name, value in self.menu_items[item_id].items()
                if not names or name in names}

    def menu_method(self, _bus, _sender, _path, _interface, method, params, invocation):
        variant = self.GLib.Variant
        args = params.unpack()
        action = None
        if method == "GetLayout":
            parent, depth, names = args
            if parent not in self.menu_items:
                invocation.return_dbus_error("org.freedesktop.DBus.Error.InvalidArgs", "Unknown menu item")
                return
            links = getattr(self, "children", {0: self.actions})

            def layout(root, remaining):
                children = [variant("(ia{sv}av)", layout(child, remaining - 1))
                            for child in links.get(root, ())] if remaining != 0 else []
                return root, self.selected_properties(root, names), children

            reply = variant("(u(ia{sv}av))", (1, layout(parent, depth)))
        elif method == "GetGroupProperties":
            ids, names = args
            reply = variant("(a(ia{sv}))", ([(item_id, self.selected_properties(item_id, names))
                                           for item_id in ids or self.menu_items if item_id in self.menu_items],))
        elif method == "GetProperty":
            item, name = args
            prop = self.menu_items.get(item, {}).get(name)
            if prop is None:
                invocation.return_dbus_error("org.freedesktop.DBus.Error.InvalidArgs", "Unknown menu property")
                return
            reply = variant("(v)", (prop,))
        elif method == "AboutToShow":
            reply = variant("(b)", (False,))
        else:
            events = args[0] if method == "EventGroup" else [args]
            for item, event, *_ in events:
                if event == "clicked" and item in self.actions:
                    action = self.actions[item]
                    break
            reply = variant("(ai)", ([],)) if method == "EventGroup" else None
        invocation.return_value(reply)
        if self.active and action is not None:
            self.after_reply(action)

    def after_reply(self, action):
        # An activation or quit can close the item as soon as the reply reaches D-Bus.
        def flushed(connection, result, *_):
            try:
                connection.flush_finish(result)
            except self.GLib.Error:
                self.fail()
                return
            if not self.closed:
                action()

        self.connection.flush(None, flushed, None)

    def expire(self):
        self.timeout = 0
        self.fail()
        return False

    def fail(self, *_):
        if not self.closed:
            self.close()
            self.unavailable(self.active)

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.cancel.cancel()
        if self.timeout:
            self.GLib.source_remove(self.timeout)
            self.timeout = 0
        if self.watcher is not None:
            for signal in self.watcher_signals:
                self.watcher.disconnect(signal)
            self.watcher = None
        if self.connection is not None:
            connection, self.connection = self.connection, None
            connection.disconnect(self.closed_id)
            for exported in reversed(self.exports):
                connection.unregister_object(exported)
            if not connection.is_closed():
                connection.close(None, None)
