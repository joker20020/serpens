"""The real wheel and WebView2 bridge, with native submission observed at the WinRT boundary."""

from importlib import metadata
import json
from pathlib import Path
import subprocess
import sys
from xml.etree import ElementTree as ET

from serpens import App
from serpens.activation import Inbox
from serpens.config import ProjectConfig
from serpens.plugins import prepare_plugins
from serpens.scaffold import create_project


def test_windows_notifications(native_windows, tmp_path, monkeypatch):
    native = native_windows
    source = Path(__file__).parents[2] / "plugins/notifications"
    site = tmp_path / "site"
    subprocess.run(["uv", "build", "--wheel", "--out-dir", tmp_path, source], check=True, timeout=60)
    wheel, = tmp_path.glob("*.whl")
    subprocess.run(["uv", "pip", "install", "--no-index", "--no-deps", "--target", site, wheel],
                   check=True, timeout=60)
    monkeypatch.syspath_prepend(str(site))
    for module in tuple(sys.modules):
        if module.split(".")[0] == "serpens_notifications":
            monkeypatch.delitem(sys.modules, module)
    import serpens_notifications as plugin

    project = create_project(tmp_path / "notify-test", template="vanilla", desktop_only=False,
                             framework_wheel=None, npm_cli=None) / "src-serpens"
    settings = project / "serpens.toml"
    settings.write_text(settings.read_text(encoding="utf-8").replace('["main"]', '["main", "detail"]') + """
[app.activation]
window = "detail"
restore = false
[plugins.notifications]
enabled = true
distribution = "serpens-notifications"
[plugins.notifications.options]
fallback_window = "main"
[plugins.notifications.options.categories.reminder]
actions = ["open"]
""", encoding="utf-8")
    caps = """
[[capabilities]]
windows = ["main", "detail"]
platforms = ["windows"]
origin = "app"
"""
    for name in ("status", "send", "cancel"):
        caps += f'[[capabilities.grants]]\npermission = "notifications:{name}"\nallow = ["reminder"]\n'
    (project / "capabilities.toml").write_text(caps + """
[[capabilities]]
windows = ["main"]
platforms = ["windows"]
origin = "app"
[[capabilities.grants]]
permission = "notifications:listen"
allow = ["reminder"]
""")
    config = ProjectConfig.load(project)
    app = App()
    plan = prepare_plugins(config, app, platform="windows", distributions=metadata.distributions(path=[str(site)]))
    calls = []
    monkeypatch.setattr(plugin, "_installed", lambda _: True)
    monkeypatch.setattr(plugin, "_database", lambda _: tmp_path / "notices.sqlite")
    monkeypatch.setattr(plugin.Windows, "status", lambda _: calls.append("query") or "granted")
    monkeypatch.setattr(plugin.Windows, "show", lambda _, *args: calls.append(args))

    def invoke(page, name, **args):
        return page.run(f"await window.serpens.invoke('notifications.{name}',{json.dumps(args)})"
                        ".catch(e=>e.message)")

    with Inbox(config.activation) as inbox, plan.activate(app) as plugins:
        inbox.notifications = app.plugin("notifications")
        host = native.make_host(project, tmp_path / "profile", native.mode,
                                commands=app.commands, topics=app.topics, plugins=plugins)
        with native.running(host):
            host.activation = inbox
            main, detail = host.windows["main"], host.windows["detail"]
            notice = dict(id="a", title="Test", body="", action="open", icon="")
            assert invoke(main, "request", category="reminder") == "PERMISSION_DENIED"
            assert invoke(main, "send", category="other", **notice) == "PERMISSION_DENIED"
            assert detail.run("""await window.serpens.listen("notifications.action",
                {category:"reminder"},()=>{}).catch(e=>e.message)""") == "PERMISSION_DENIED"
            assert not calls
            assert main.run("""await (async () => {
              window.events = [];
              for (const name of ["action", "closed"])
                await window.serpens.listen("notifications."+name, {category:"reminder"}, e=>events.push(e));
              return true;
            })()""")
            assert invoke(main, "send", category="reminder", **notice)["state"] == "submitted"
            assert invoke(detail, "cancel", category="reminder", id="a")["code"] == "NOT_OWNER"
            assert invoke(detail, "send", category="reminder", **notice)["code"] == "NOT_OWNER"
            _, xml, _, _, dismissed, _ = calls[1]
            dismissed("timed_out")
            host.wait(lambda: main.evaluate("events.length") == 1, "owner close callback")
            assert main.evaluate("events[0].reason") == "timed_out"
            url = ET.fromstring(xml).get("launch")
            assert inbox.enqueue([plugin.claim(config, url)])
            inbox.last = 0
            inbox.pump(host)
            assert len(inbox.pending()) == 1 and main.evaluate("events.length") == 1
            detail.control("close", None)
            host.wait(lambda: not inbox.pending(), "authorized fallback after target destruction")
            assert main.evaluate("events.length") == 2
            action = main.evaluate("events[1]")
            assert action.pop("requestId") and action == {"category": "reminder", "id": "a", "action": "open"}
            assert invoke(main, "cancel", category="reminder", id="a")["code"] == "NOT_OWNER"
