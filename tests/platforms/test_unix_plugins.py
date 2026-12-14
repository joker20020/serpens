"""Run only on the dedicated macOS runner or in the repo's isolated Ubuntu display session."""

import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time

import pytest

from serpens.__main__ import _host, load_app
from serpens.activation import Inbox
from serpens.config import ProjectConfig
from serpens.distribution.activation import desktop_events
from serpens.plugins import prepare_plugins
from serpens.scaffold import create_project


pytestmark = pytest.mark.skipif(
    sys.platform not in {"darwin", "linux"} or os.getenv("SERPENS_TEST_UNIX_DESKTOP") != "1",
    reason="Use the native Unix desktop acceptance environment",
)


@pytest.fixture(params=[os.environ["IPC_MODE"]] if os.getenv("IPC_MODE") else ["brownfield", "isolation"])
def config(request, tmp_path):
    project = create_project(tmp_path / "desktop-smoke", template="vanilla", desktop_only=False,
                             framework_wheel=None, npm_cli=None) / "src-serpens"
    settings = project / "serpens.toml"
    settings.write_text(settings.read_text().replace("[app]", '[app]\nidentifier = "org.example.SerpensSmoke"') + """
[app.activation]
single_instance = true
restore = false
[[build.protocols]]
id = "launch"
schemes = ["serpens-smoke"]
hosts = ["open"]
[plugins.shortcuts]
distribution = "serpens-global-shortcut"
enabled = true
[plugins.shortcuts.options.bindings]
toggle = "CmdOrCtrl+Shift+F7"
[plugins.notifications]
distribution = "serpens-notifications"
enabled = true
[plugins.notifications.options.categories.test]
actions = ["open"]
""")
    with (project / "capabilities.toml").open("a") as caps:
        for permission, resource in (("shortcuts:register", "toggle"), ("shortcuts:listen", "toggle"),
                                     ("shortcuts:unregister", "toggle"), ("notifications:status", "test"),
                                     ("serpens:open-url", "launch")):
            caps.write(f'\n[[capabilities.grants]]\npermission = "{permission}"\nallow = ["{resource}"]\n')
    return ProjectConfig.load(project, mode=request.param)


def test_native_plugin_grants_and_cleanup(config, tmp_path):
    system = "macos" if sys.platform == "darwin" else "linux"
    app = load_app(config)
    plan = prepare_plugins(config, app, platform=system)
    with Inbox(config.activation) as inbox, plan.activate(app) as plugins:
        host = _host(config, app, tmp_path / "profile", None, plugins, visible=True)
        with host:
            print(platform.platform(), platform.machine(), host.actual_desktop, host.engine_version, config.mode)
            host.activation = inbox
            main = host.windows["main"]
            assert main.run("""await window.serpens.invoke("notifications.request",{category:"test"})
                            .catch(e=>e.message)""") == "PERMISSION_DENIED"
            assert main.run("""await window.serpens.invoke("notifications.status",{category:"other"})
                            .catch(e=>e.message)""") == "PERMISSION_DENIED"
            assert main.run("""await window.serpens.invoke("notifications.status",{category:"test"})""") == {
                "state": "unsupported", "code": "NOT_INSTALLED"}
            assert main.run("""await window.serpens.invoke("shortcuts.register",{actions:["other"]})
                            .catch(e=>e.message)""") == "PERMISSION_DENIED"
            assert main.run("""await (async () => {
              window.opened = []; window.presses = [];
              await window.serpens.listen("serpens.activation.url",{route:"launch"},e=>opened.push(e.value));
              await window.serpens.listen("shortcuts.triggered",{action:"toggle"},e=>presses.push(e.state));
              return true;
            })()""")
            assert inbox.enqueue(desktop_events(config, ["serpens-smoke://open/"]))
            host.wait(lambda: not inbox.pending(), "activation acknowledged")
            assert main.run("window.opened") == ["serpens-smoke://open/"]
            result = main.run("""await window.serpens.invoke("shortcuts.register",{actions:["toggle"]})""")
            print("Shortcut registration", result)
            if host.actual_desktop == "wayland":
                # Weston in this job does not provide a GlobalShortcuts portal.
                assert result["code"] in ("UNAVAILABLE", "DENIED")
            else:
                assert result["ok"]
                if host.actual_desktop == "x11":
                    from serpens_global_shortcut.linux import X11

                    competing = X11(host.GLib)
                    try:
                        with pytest.raises(OSError, match="already in use"):
                            competing.register(1, 6, 118)
                    finally:
                        competing.close()
                    subprocess.run(["xdotool", "key", "ctrl+shift+F7", "Caps_Lock",
                                    "ctrl+shift+F7", "Caps_Lock"], timeout=5, check=True)
                    host.wait(lambda: len(main.run("window.presses")) >= 4, "passive X11 grab")
                    assert main.run("window.presses") == ["Pressed", "Released"] * 2
                assert main.run("""await window.serpens.invoke("shortcuts.unregister",{actions:["toggle"]})""")["ok"]
                assert main.run("""await window.serpens.invoke("shortcuts.register",{actions:["toggle"]})""")["ok"]
                prior = main.session
                main.view.reload()
                host.wait(lambda: main.ready and main.session is not prior, "revoke registrations after reload")
        assert not app.plugin("shortcuts")._registered


@pytest.mark.skipif(sys.platform != "linux" or os.getenv("DESKTOP") != "x11", reason="isolated Xvfb and Dunst")
def test_real_freedesktop_notifications(config):
    with subprocess.Popen(["dunst", "-config", "/dev/null"]) as daemon:
        try:
            subprocess.run(["gdbus", "wait", "--session", "--timeout", "5",
                            "org.freedesktop.Notifications"], check=True, timeout=7)
            assert daemon.poll() is None
            _submit(config)
        finally:
            if daemon.poll() is None:
                daemon.terminate()
                daemon.wait(timeout=5)


def _submit(config):
    from gi.repository import GLib
    from serpens_notifications.linux import Freedesktop

    backend = Freedesktop(config, lambda _: None)
    try:
        assert backend.status() == "unknown"
        print("Desktop capabilities", sorted(backend.capabilities))
        closed = []
        for title in ("Initial", "Replacement"):
            backend.show("test", backend.compose(title, "Message", None, "", True),
                         time.time() + 30, True, closed.append, 3)
        assert len(backend.live) == 1
        backend.cancel("test")
        until = time.monotonic() + 5
        while not closed and time.monotonic() < until:
            GLib.MainContext.default().iteration(False)
            time.sleep(0.01)
        assert closed and not backend.live
    finally:
        backend.close()


@pytest.mark.skipif(sys.platform != "linux", reason="GApplication D-Bus action dispatch")
def test_desktop_notification_action_bus(config):
    from gi.repository import Gio, GLib
    from serpens_notifications.linux import ApplicationNotifications

    events = []
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    backend = ApplicationNotifications(config, events.append, Gio, GLib, bus, False)
    try:
        actions = Gio.DBusActionGroup.get(bus, config.identifier, backend.app.get_dbus_object_path())
        until = time.monotonic() + 5
        while "notice" not in actions.list_actions() and time.monotonic() < until:
            GLib.MainContext.default().iteration(False)
            time.sleep(0.01)
        assert "notice" in actions.list_actions()
        actions.activate_action("notice", GLib.Variant("s", "test-ticket"))
        until = time.monotonic() + 5
        while not events and time.monotonic() < until:
            GLib.MainContext.default().iteration(False)
            time.sleep(0.01)
        assert events == ["test-ticket"]
    finally:
        backend.close()


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS packaging toolchain")
def test_relocated_mac_application(config, tmp_path):
    from serpens.bundle import build

    plan = prepare_plugins(config, load_app(config), platform="macos")
    output = build(config, plan, tmp_path / "output", "app", None)
    relocated = tmp_path / "Relocated Serpens 测试.app"
    shutil.move(output, relocated)
    launch = relocated / "Contents/MacOS" / config.package_id
    subprocess.run([launch, "--verify", "--profile", tmp_path / "profile"], cwd=tmp_path, check=True, timeout=90)
    subprocess.run(["codesign", "--verify", "--strict", relocated], check=True, timeout=30)
