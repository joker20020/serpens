"""One-shot OS location requests. No background location watcher remains after a call."""

from concurrent.futures import Future
from contextlib import suppress
from functools import cache
from pathlib import Path
import sys
import time

from .base import Refused


def locate(config, ctx, *, authorize):
    try:
        if sys.platform == "darwin":
            return _mac(config, ctx, authorize)
        return _linux(config, ctx, authorize)
    except Refused as exc:
        if authorize and str(exc) == "APPROVAL_REQUIRED":
            return "denied"
        raise


def _linux(config, ctx, authorize):
    from gi.repository import Gio, GLib

    # Never claim another application's desktop entry on an arbitrary development run.
    name = config.package_id
    launcher = Path("/usr/bin") / name
    if (config.root.parent != Path("/opt") / name or not launcher.is_file()
            or not (Path("/usr/share/applications") / (name + ".desktop")).is_file()):
        raise Refused("NOT_INSTALLED")
    flags = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
    try:
        address = Gio.dbus_address_get_for_bus_sync(Gio.BusType.SYSTEM, None)
        connection = Gio.DBusConnection.new_for_address_sync(address, flags, None, None)
        try:
            return _geoclue(name, ctx, authorize, connection, GLib.Variant)
        finally:
            with suppress(GLib.Error):
                connection.close_sync(None)
    except GLib.Error as error:
        reason = Gio.DBusError.get_remote_error(error) or ""
        if reason.endswith((".AccessDenied", ".NotAuthorized")):
            raise Refused("APPROVAL_REQUIRED") from None
        raise Refused("UNAVAILABLE") from None


def _geoclue(name, ctx, authorize, connection, variant):
    service = "org.freedesktop.GeoClue2"
    manager = "/org/freedesktop/GeoClue2/Manager"
    properties = "org.freedesktop.DBus.Properties"
    client_api = service + ".Client"

    def call(path, interface, method, arguments=None, timeout=3000):
        reply = connection.call_sync(service, path, interface, method, arguments, None, 0, timeout, None)
        return reply.unpack()

    client, = call(manager, service + ".Manager", "CreateClient")
    try:
        for key, value in (("DesktopId", variant("s", name)), ("RequestedAccuracyLevel", variant("u", 4))):
            call(client, properties, "Set", variant("(ssv)", (client_api, key, value)))
        ctx.check_cancelled()
        call(client, client_api, "Start", timeout=30000)
        until = time.monotonic() + 30
        while True:
            ctx.check_cancelled()
            state, = call(client, properties, "GetAll", variant("(s)", (client_api,)))
            if not state["Active"]:
                raise Refused("APPROVAL_REQUIRED")
            if authorize:
                return "allowed"
            if state["Location"] != "/":
                point, = call(state["Location"], properties, "GetAll", variant("(s)", (service + ".Location",)))
                return {key.lower(): point[key] for key in ("Latitude", "Longitude", "Accuracy")}
            if time.monotonic() >= until:
                raise Refused("TIMEOUT")
            time.sleep(.2)
    finally:
        # A private connection is closed as a last resort if the service is gone.
        with suppress(Exception):
            call(client, client_api, "Stop")
        with suppress(Exception):
            call(manager, service + ".Manager", "DeleteClient", variant("(o)", (client,)))


@cache
def _delegate():
    import CoreLocation as CL
    import Foundation
    import objc

    class SerpensLocationDelegate(Foundation.NSObject, protocols=[objc.protocolNamed("CLLocationManagerDelegate")]):
        def locationManagerDidChangeAuthorization_(self, manager):
            if self.answer.done():
                return
            status = manager.authorizationStatus()
            if status == CL.kCLAuthorizationStatusNotDetermined:
                return
            if status not in (CL.kCLAuthorizationStatusAuthorizedAlways, CL.kCLAuthorizationStatusAuthorizedWhenInUse):
                self.answer.set_exception(Refused("APPROVAL_REQUIRED"))
            elif self.authorize:
                self.answer.set_result("allowed")

        def locationManager_didUpdateLocations_(self, manager, locations):
            if self.answer.done() or self.authorize or not locations:
                return
            if manager.authorizationStatus() not in (CL.kCLAuthorizationStatusAuthorizedAlways,
                                                      CL.kCLAuthorizationStatusAuthorizedWhenInUse):
                self.answer.set_exception(Refused("APPROVAL_REQUIRED"))
                return
            item = locations[-1]
            if item.horizontalAccuracy() < 0:
                self.answer.set_exception(Refused("UNAVAILABLE"))
                return
            coordinates = item.coordinate()
            self.answer.set_result({"latitude": coordinates.latitude, "longitude": coordinates.longitude,
                                    "accuracy": item.horizontalAccuracy()})

        def locationManager_didFailWithError_(self, manager, error):
            if not self.answer.done():
                self.answer.set_exception(Refused("APPROVAL_REQUIRED" if error.code() == CL.kCLErrorDenied
                                                  else "UNAVAILABLE"))

    return SerpensLocationDelegate


def _mac(config, ctx, authorize):
    import AppKit as NS
    import CoreLocation as CL
    from Foundation import NSBundle

    answer = Future()

    def begin():
        bundle = NSBundle.mainBundle()
        if (bundle.bundleIdentifier() != config.identifier
                or not bundle.objectForInfoDictionaryKey_("NSLocationWhenInUseUsageDescription")):
            raise Refused("NOT_INSTALLED")
        if not NS.NSApplication.sharedApplication().isActive():
            raise Refused("APPROVAL_REQUIRED")
        manager = CL.CLLocationManager.alloc().init()
        delegate = _delegate().alloc().init()
        delegate.answer, delegate.authorize = answer, authorize
        manager.setDelegate_(delegate)
        status = manager.authorizationStatus()
        if status == CL.kCLAuthorizationStatusNotDetermined:
            if not authorize:
                raise Refused("APPROVAL_REQUIRED")
            manager.requestWhenInUseAuthorization()
        else:
            delegate.locationManagerDidChangeAuthorization_(manager)
            if not authorize and not answer.done():
                manager.requestLocation()
        return manager, delegate

    manager, delegate = ctx.window.run_on_ui(begin).result(timeout=5)
    try:
        until = time.monotonic() + 30
        while not answer.done():
            ctx.check_cancelled()
            if time.monotonic() >= until:
                raise Refused("TIMEOUT")
            time.sleep(.05)
        return answer.result()
    finally:
        def dispose():
            manager.setDelegate_(None)
            manager.stopUpdatingLocation()
        (ctx.app or ctx.window).run_on_ui(dispose)
