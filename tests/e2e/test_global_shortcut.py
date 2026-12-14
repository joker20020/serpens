"""Install the actual plugin wheel and exercise the Win32 thread message route."""

import ctypes
from importlib import metadata
import json
from pathlib import Path
import subprocess
import sys

from serpens import App
from serpens.config import ProjectConfig
from serpens.plugins import prepare_plugins
from serpens.scaffold import create_project


def test_windows_shortcut_lifetime(native_windows, tmp_path, monkeypatch):
    native = native_windows
    source = Path(__file__).parents[2] / "plugins/global-shortcut"
    site = tmp_path / "site"
    subprocess.run(["uv", "build", "--wheel", "--out-dir", str(tmp_path), str(source)], check=True, timeout=60)
    wheel, = tmp_path.glob("*.whl")
    subprocess.run(["uv", "pip", "install", "--no-index", "--no-deps", "--target", str(site), str(wheel)],
                   check=True, timeout=60)
    monkeypatch.syspath_prepend(str(site))
    for module in tuple(sys.modules):
        if module.split(".")[0] == "serpens_global_shortcut":
            monkeypatch.delitem(sys.modules, module)
    project = create_project(tmp_path / "shortcut-test", template="vanilla", desktop_only=False,
                             framework_wheel=None, npm_cli=None) / "src-serpens"
    config = project / "serpens.toml"
    config.write_text(config.read_text(encoding="utf-8").replace('["main"]', '["main", "other"]') + """
[plugins.shortcuts]
enabled = true
distribution = "serpens-global-shortcut"
[plugins.shortcuts.options.bindings]
restore = "Ctrl+Alt+Shift+F8"
blocked = "Ctrl+Alt+Shift+F9"
second = "Ctrl+Alt+Shift+F10"
""", encoding="utf-8")
    (project / "capabilities.toml").write_text("""
[[capabilities]]
windows = ["main", "other"]
platforms = ["windows"]
origin = "app"
[[capabilities.grants]]
permission = "shortcuts:register"
allow = ["restore", "blocked", "second"]
deny = ["blocked"]
[[capabilities.grants]]
permission = "shortcuts:unregister"
allow = ["restore", "second"]
[[capabilities.grants]]
permission = "shortcuts:query"
allow = ["restore"]
[[capabilities.grants]]
permission = "shortcuts:listen"
allow = ["restore"]
""", encoding="utf-8")
    app = App()
    plan = prepare_plugins(ProjectConfig.load(project), app, platform="windows",
                           distributions=metadata.distributions(path=[str(site)]))

    def invoke(window, name, **params):
        return window.run(f"await window.serpens.invoke('shortcuts.{name}',{json.dumps(params)})"
                          ".catch(error=>error.message)")

    def available():
        # Probe from a separate process so Win32 cannot replace the same thread's registration.
        probe = "import ctypes as c; print(c.windll.user32.RegisterHotKey(None,1,7,0x77))"
        return subprocess.check_output([sys.executable, "-c", probe], timeout=10).strip() == b"1"

    with plan.activate(app) as plugins:
        service = app.plugin("shortcuts")
        host = native.make_host(project, tmp_path / "profile", native.mode,
                                commands=app.commands, topics=app.topics, plugins=plugins)
        with native.running(host):
            main, other = host.windows["main"], host.windows["other"]
            assert available()
            assert invoke(main, "register", actions=["restore", "blocked"]) == "PERMISSION_DENIED"
            for invalid in ([], ["restore", 7], ["restore", "restore"]):
                assert invoke(main, "register", actions=invalid) == "INVALID_ARGUMENT"
            assert not any(row["stage"] == "handler" for row in host.trace)
            assert available()
            blocker = ("import ctypes as c,sys; "
                       "print(c.windll.user32.RegisterHotKey(None,1,7,0x79),flush=True); "
                       "sys.stdin.readline()")
            with subprocess.Popen([sys.executable, "-c", blocker], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW) as process:
                try:
                    assert process.stdout.readline().strip() == b"1"
                    result = invoke(main, "register", actions=["restore", "second"])
                    assert result == {"ok": False, "code": "UNAVAILABLE"}
                    assert available()  # Earlier registration in this batch was undone.
                finally:
                    process.stdin.close()
                    process.wait(timeout=5)
            assert service.register("second", lambda event: None)["ok"]
            assert invoke(main, "register", actions=["restore", "second"])["code"] == "ALREADY_REGISTERED"
            assert available()
            for window in [main, other]:
                window.run("""await (async () => {
                  window.received = [];
                  window.stop = await window.serpens.listen('shortcuts.triggered', {action:'restore'},
                    event => window.received.push(event));
                  return true;
                })()""")
            assert invoke(main, "register", actions=["restore"])["ok"]
            assert not available()
            assert invoke(main, "is_registered", action="restore")["registered"]
            assert not invoke(other, "is_registered", action="restore")["registered"]
            assert invoke(other, "unregister", actions=["restore"])["code"] == "NOT_REGISTERED"
            assert not available()
            token = service._registered["restore"].token
            # The test injects only the documented hotkey message, never a system-wide keypress.
            user = ctypes.windll.user32
            thread = ctypes.windll.kernel32.GetCurrentThreadId()
            assert user.PostThreadMessageW(thread, 0x0312, token, (0x77 << 16) | 7)
            host.wait(lambda: main.evaluate("window.received.length") == 1, "hotkey delivery")
            assert main.evaluate("window.received[0].action") == "restore"
            assert other.evaluate("window.received") == []
            main.reload()
            assert available()
            assert invoke(main, "register", actions=["restore"])["ok"]
            assert not available()
            assert invoke(main, "unregister", actions=["restore"])["ok"]
            assert available()
            assert invoke(main, "register", actions=["restore"])["ok"]
        assert available()
        assert service.is_registered("second")
    assert not service._registered
