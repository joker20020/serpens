"""Controlled system permission flows. No actual position is requested."""

from concurrent.futures import Future
from types import SimpleNamespace
import sys

import pytest

from serpens import AppPaths, CommandContext
from serpens.build_deb import _write_metadata
from serpens.config import BuildSettings
from serpens.distribution.macos import _metadata
from serpens.extensions import geolocation
from serpens.extensions.system import Location


class UI:
    def run_on_ui(self, fn):
        result = Future()
        result.set_result(fn())
        return result


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setattr(AppPaths, "app_data_dir", lambda _: tmp_path / "data")
    return SimpleNamespace(root=tmp_path, package_id="demo", identifier="org.example.demo", title="Demo",
                           version="1.0.0", build=BuildSettings(), plugins=(("geolocation", "serpens-geolocation"),),
                           plugin_options={"geolocation": {}})


def test_packaged_location_consent(config, tmp_path):
    with pytest.raises(ValueError, match="usage_description"):
        _metadata(config)
    config.plugin_options["geolocation"]["usage_description"] = "Find nearby libraries"
    info = _metadata(config)
    assert info["NSLocationUsageDescription"] == info["NSLocationWhenInUseUsageDescription"] == "Find nearby libraries"
    app = tmp_path / "opt/demo"
    app.mkdir(parents=True)
    (app / "manifest.json").write_text('{"plugins":["geolocation"]}', encoding="utf-8")
    _write_metadata(tmp_path, "demo", config.version, config.title, None, config.build)
    assert "geoclue-2.0" in (tmp_path / "DEBIAN/control").read_text(encoding="utf-8")


def test_geoclue_authorization_and_cleanup(config, monkeypatch):
    class Bus:
        active = False

        def __init__(self):
            self.calls = []

        def call_sync(self, service, path, interface, operation, arguments, *_):
            self.calls.append((operation, arguments))
            if operation == "CreateClient":
                values = ("/client",)
            elif operation == "GetAll" and path == "/client":
                values = ({"Active": self.active, "Location": "/point"},)
            elif operation == "GetAll" and path == "/point":
                values = ({"Latitude": 1, "Longitude": 2, "Accuracy": 3},)
            else:
                values = ()
            return SimpleNamespace(unpack=lambda: values)

    bus = Bus()
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(geolocation, "_linux", lambda cfg, ctx, auth: geolocation._geoclue(
        cfg.package_id, ctx, auth, bus, lambda _, data: data))
    service = Location("geolocation", config)
    ctx = CommandContext(window=UI())
    assert service.call("request", "current", context=ctx)["value"] == {"state": "denied"}
    assert ("Set", ("org.freedesktop.GeoClue2.Client", "DesktopId", "demo")) in bus.calls
    assert service.call("position", "current", context=ctx)["code"] == "APPROVAL_REQUIRED"
    bus.active = True
    assert service.call("request", "current", context=ctx)["value"] == {"state": "allowed"}
    assert service.call("position", "current", context=ctx)["value"] == {
        "latitude": 1, "longitude": 2, "accuracy": 3}
    bus.active = False
    assert service.call("position", "current", context=ctx)["code"] == "APPROVAL_REQUIRED"
    events = [event for event, _ in bus.calls]
    assert events.count("CreateClient") == events.count("Stop") == events.count("DeleteClient") == 4


def test_core_location_consent_and_revocation(config, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")

    class Object:
        @classmethod
        def alloc(cls):
            return cls()

        def init(self):
            return self

        def __init_subclass__(cls, **_):
            pass

    class Manager(Object):
        status = 0
        next_status = 2
        closed = 0

        def authorizationStatus(self):
            return self.status

        def setDelegate_(self, delegate):
            self.delegate = delegate

        def requestWhenInUseAuthorization(self):
            self.status = self.next_status
            self.delegate.locationManagerDidChangeAuthorization_(self)

        def requestLocation(self):
            point = SimpleNamespace(coordinate=lambda: SimpleNamespace(latitude=1, longitude=2),
                                    horizontalAccuracy=lambda: 3)
            self.delegate.locationManager_didUpdateLocations_(self, [point])

        def stopUpdatingLocation(self):
            Manager.closed += 1

    bundle = SimpleNamespace(bundleIdentifier=lambda: config.identifier,
                             objectForInfoDictionaryKey_=lambda name: "Display local map")
    monkeypatch.setitem(sys.modules, "Foundation", SimpleNamespace(
        NSObject=Object, NSBundle=SimpleNamespace(mainBundle=lambda: bundle)))
    monkeypatch.setitem(sys.modules, "AppKit", SimpleNamespace(
        NSApplication=SimpleNamespace(sharedApplication=lambda: SimpleNamespace(isActive=lambda: True))))
    monkeypatch.setitem(sys.modules, "objc", SimpleNamespace(protocolNamed=lambda _: "delegate"))
    monkeypatch.setitem(sys.modules, "CoreLocation", SimpleNamespace(
        CLLocationManager=Manager, kCLAuthorizationStatusAuthorizedAlways=3,
        kCLAuthorizationStatusAuthorizedWhenInUse=4, kCLAuthorizationStatusNotDetermined=0))
    service = Location("geolocation", config)
    ctx = CommandContext(window=UI())
    geolocation._delegate.cache_clear()
    try:
        assert service.call("request", "current", context=ctx)["value"] == {"state": "denied"}
        Manager.next_status = 4
        assert service.call("request", "current", context=ctx)["value"] == {"state": "allowed"}
        Manager.status = 4
        assert service.call("position", "current", context=ctx)["value"]["accuracy"] == 3
        Manager.status = 2
        assert service.call("position", "current", context=ctx)["code"] == "APPROVAL_REQUIRED"
        assert Manager.closed == 4
    finally:
        geolocation._delegate.cache_clear()
