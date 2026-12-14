import shutil

import pytest

from test_bridge import EXAMPLE, make_app


WATCHER = "org.kde.StatusNotifierWatcher"
WATCHER_PATH = "/StatusNotifierWatcher"
ITEM = "org.kde.StatusNotifierItem"
ITEM_PATH = "/StatusNotifierItem"
DBUS = "org.freedesktop.DBus"
DBUS_PATH = "/org/freedesktop/DBus"


class TrayWatcher:
    """A controllable session-bus tray host for the native GTK fixtures."""

    def __init__(self, Gio, GLib):
        self.Gio, self.GLib = Gio, GLib
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.owned = self.bus.call_sync(
            DBUS, DBUS_PATH, DBUS, "RequestName", GLib.Variant("(su)", (WATCHER, 4)),
            None, Gio.DBusCallFlags.NONE, 1000, None,
        ).unpack() == (1,)
        if not self.owned:
            pytest.skip("The session bus already has a desktop tray watcher.")
        self.present = True
        self.registrations = []
        node = Gio.DBusNodeInfo.new_for_xml(f"""
            <node><interface name="{WATCHER}">
              <property name="IsStatusNotifierHostRegistered" type="b" access="read"/>
              <signal name="StatusNotifierHostUnregistered"/>
              <method name="RegisterStatusNotifierItem"><arg type="s" direction="in"/></method>
            </interface></node>
        """)
        self.object_id = self.bus.register_object(WATCHER_PATH, node.interfaces[0], self.register,
                                                  self.get_property, None)

    def get_property(self, *_):
        return self.GLib.Variant("b", self.present)

    def register(self, _bus, _sender, _path, _interface, _method, params, invocation):
        self.registrations.append((params.unpack()[0], invocation))

    def release(self):
        if self.owned:
            self.bus.call_sync(DBUS, DBUS_PATH, DBUS, "ReleaseName",
                               self.GLib.Variant("(s)", (WATCHER,)), None,
                               self.Gio.DBusCallFlags.NONE, 1000, None)
            self.owned = False

    def close(self):
        self.release()
        self.bus.unregister_object(self.object_id)

    def call(self, host, service, path, interface, method, signature, args):
        result = []

        def completed(connection, response, *_):
            try:
                result.append(connection.call_finish(response).unpack())
            except self.GLib.Error as error:
                result.append(error)

        self.bus.call(service, path, interface, method, self.GLib.Variant(signature, args),
                      None, self.Gio.DBusCallFlags.NONE, 2000, None, completed, None)
        host.wait(lambda: bool(result), f"D-Bus {method}")
        if isinstance(result[0], self.GLib.Error):
            raise result[0]
        return result[0]

    def has_owner(self, service):
        return self.bus.call_sync(DBUS, DBUS_PATH, DBUS, "NameHasOwner",
                                  self.GLib.Variant("(s)", (service,)), None,
                                  self.Gio.DBusCallFlags.NONE, 1000, None).unpack()[0]

    def accept(self, host, index):
        host.wait(lambda: len(self.registrations) > index, "tray registration offered")
        service, invocation = self.registrations[index]
        invocation.return_value(self.GLib.Variant("()", ()))
        return service


@pytest.fixture
def tray_application(native, tmp_path):
    if native.platform != "linux":
        pytest.skip("Requires a GTK desktop.")
    from gi.repository import Gio, GLib

    project = shutil.copytree(EXAMPLE, tmp_path / "project")
    config = project / "serpens.toml"
    config.write_text(config.read_text(encoding="utf-8").replace(
        "[app]\n", "[app]\nminimize_to_tray = true\n", 1,
    ), encoding="utf-8")
    watcher = TrayWatcher(Gio, GLib)
    try:
        app = make_app(native, project, tmp_path / "profile", native.mode, visible=True)
        with native.running(app):
            yield app, watcher
    finally:
        watcher.close()


def test_dynamic_linux_tray_nested_menu_and_removal(tray_application):
    from serpens.host.webkit_menu import ensure

    host, watcher = tray_application
    menus = ensure(host.windows["main"])
    items = [{"id": "view", "text": "View", "items": [
        {"id": "preview", "text": "Preview", "checked": True}, {"id": "line", "separator": True}]}]
    registered = menus.tray("create", {"id": "doc", "items": items})
    service = watcher.accept(host, 0)
    host.wait(registered.done, "native icon registered")
    assert registered.result() is True
    _, root = watcher.call(host, service, "/MenuBar", "com.canonical.dbusmenu", "GetLayout", "(iias)", (0, -1, []))
    nested = root[2][0][2]
    assert nested[0][1]["toggle-state"] == 1
    assert nested[1][1]["type"] == "separator"
    assert menus.tray("remove", {"id": "doc"})
    host.wait(lambda: not watcher.has_owner(service), "native icon released")


def test_linux_tray_waits_for_registration_and_restores_same_document(tray_application):
    host, watcher = tray_application
    main = host.windows["main"]
    secondary = host.windows["settings"]
    assert secondary.minimize_button is None
    session = main.session
    main.minimize_button.emit("clicked")
    host.wait(lambda: watcher.registrations, "tray registration")
    assert main.widget.get_visible()
    service = watcher.accept(host, 0)
    host.wait(lambda: not main.widget.get_visible(), "window hidden in tray")
    assert secondary.widget.get_visible()
    assert main.session is session
    properties, = watcher.call(
        host, service, ITEM_PATH, "org.freedesktop.DBus.Properties", "GetAll", "(s)", (ITEM,),
    )
    assert properties["Status"] == "Active"
    assert properties["Title"] == main.widget.get_title()
    watcher.call(host, service, ITEM_PATH, ITEM, "Activate", "(ii)", (10, 20))
    host.wait(lambda: main.widget.get_visible() and not watcher.has_owner(service), "tray activation")
    assert main.session is session
    assert main.run("await window.test.read('personal')") == {"title": "Plan", "body": "Friday"}


def test_linux_tray_falls_back_when_host_unavailable_or_registration_rejected(tray_application):
    host, watcher = tray_application
    main = host.windows["main"]
    watcher.present = False
    main.minimize_button.emit("clicked")
    host.wait(lambda: main.tray is None, "ordinary minimize without a tray host")
    assert main.widget.get_visible()
    assert not watcher.registrations

    watcher.present = True
    main.widget.present()
    main.minimize_button.emit("clicked")
    host.wait(lambda: watcher.registrations, "rejected tray registration")
    service, invocation = watcher.registrations[0]
    invocation.return_dbus_error("org.example.TrayError", "Registration refused")
    host.wait(lambda: main.tray is None and not watcher.has_owner(service), "ordinary minimize on rejection")
    assert main.widget.get_visible()


@pytest.mark.parametrize("loss", ["watcher", "host"])
def test_linux_tray_restores_when_tray_disappears(tray_application, loss):
    host, watcher = tray_application
    main = host.windows["main"]
    main.minimize_button.emit("clicked")
    service = watcher.accept(host, 0)
    host.wait(lambda: not main.widget.get_visible(), "window hidden in tray")
    if loss == "watcher":
        watcher.release()
    else:
        watcher.present = False
        watcher.bus.emit_signal(None, WATCHER_PATH, WATCHER, "StatusNotifierHostUnregistered", None)
    host.wait(lambda: main.widget.get_visible() and not watcher.has_owner(service), "tray-loss restore")


def test_linux_tray_menu_exit_releases_its_registration(tray_application):
    host, watcher = tray_application
    calls = []
    host.tray_items["sync"] = ("Sync", lambda window, handle: calls.append(window.label))
    main = host.windows["main"]
    main.minimize_button.emit("clicked")
    service = watcher.accept(host, 0)
    host.wait(lambda: not main.widget.get_visible(), "window hidden in tray")
    menu, = watcher.call(host, service, ITEM_PATH, "org.freedesktop.DBus.Properties",
                         "Get", "(ss)", (ITEM, "Menu"))
    _, (_, _, children) = watcher.call(host, service, menu, "com.canonical.dbusmenu",
                                     "GetLayout", "(iias)", (0, 1, []))
    entries = {properties["label"]: item_id for item_id, properties, _ in children}
    assert set(entries) == {"Open", "Sync", "Exit"}
    watcher.call(host, service, menu, "com.canonical.dbusmenu", "Event",
                 "(isvu)", (entries["Sync"], "clicked", watcher.GLib.Variant("s", ""), 0))
    host.wait(lambda: bool(calls), "custom tray action")
    assert calls == ["main"] and not main.widget.get_visible()
    watcher.call(host, service, menu, "com.canonical.dbusmenu", "Event",
                 "(isvu)", (entries["Exit"], "clicked", watcher.GLib.Variant("s", ""), 0))
    host.serve()
    assert host.quit_requested.is_set()
    main.close()
    host.wait(lambda: not watcher.has_owner(service), "exit removes tray item")
