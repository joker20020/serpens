"""Opt-in registry lifecycle checks in each supported installer hive."""

import os
from uuid import uuid4

import pytest

from serpens.notification_identity import scheme
from serpens.windows_associations import CLASSES, COMMAND, RECEIPT, Registry, reconcile


@pytest.mark.skipif(os.name != "nt" or os.getenv("SERPENS_TEST_INSTALL") != "1", reason="Windows registry")
@pytest.mark.parametrize("scope", ["currentUser", "perMachine"]
                         if os.getenv("SERPENS_TEST_MACHINE_INSTALL") == "1" else ["currentUser"])
def test_windows_registry_upgrade_and_remove(tmp_path, scope):
    registry = Registry(scope)
    package = "sp-test-" + uuid4().hex[:12]
    registration = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{package}"
    previous, current = (tmp_path / ("payload-" + c*16) for c in "ab")
    old, new = package + "-old", package + "-new"
    command = rf"{CLASSES}\{new}\{COMMAND}"
    prog = f"Serpens.{package}.note"
    targets = [registration, CLASSES + "\\" + prog, CLASSES + "\\Serpens." + package + ".open"]
    identity = rf"{CLASSES}\AppUserModelId\{package}"
    protocol = rf"{CLASSES}\{scheme(package)}"
    targets.extend([identity, protocol])
    for item in old, new:
        targets.extend([CLASSES + "\\" + item, CLASSES + "\\." + item])
    assert not any(registry.exists(path) for path in targets)

    def publish(bundle, route):
        registry.set(registration, "BundleDirectory", (str(bundle), 1))
        reconcile(registry, package, bundle, {
            "payload": bundle.name, "name": package,
            "notification": {"id": package, "icon": "icon.png"},
            "files": [{"id": "note", "extensions": [route], "name": "Test"}],
            "protocols": [{"id": "open", "schemes": [route], "hosts": ["open"]}],
        })

    bundle = previous
    try:
        publish(bundle, old)
        assert registry.get(rf"{CLASSES}\.{old}\OpenWithProgids", prog) == (None, 0)
        bundle = current
        publish(bundle, new)
        assert not registry.exists(CLASSES + "\\" + old)
        assert not registry.exists(CLASSES + "\\." + old)
        assert str(bundle) in registry.get(command, "")[0]
        assert registry.get(identity, "SerpensOwner") == (str(bundle), 1)
        assert registry.get(identity, "DisplayName") == (package, 1)
        assert registry.get(rf"{protocol}\{COMMAND}", "")[0].endswith('--serpens-open notification "%1"')
        reconcile(registry, package, bundle, {"payload": bundle.name, "name": package, "files": [],
                                             "protocols": [], "notification": {"id": package, "icon": "icon.png"}})
        assert registry.exists(identity) and registry.exists(protocol) and not registry.exists(command)
        reconcile(registry, package, bundle, None)
        assert not any(registry.exists(path) for path in targets[1:])
    finally:
        if registry.get(registration, RECEIPT):
            reconcile(registry, package, bundle, None)
        if registry.get(registration, "BundleDirectory") == (str(bundle), 1):
            registry.set(registration, "BundleDirectory", None)
            registry.clean({registration})
