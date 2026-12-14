"""Use real isolated and brownfield documents without granting generic file access."""

import json

from serpens import App
from serpens.config import ProjectConfig
from serpens.scaffold import create_project


def test_scoped_multidocument_delivery(native, tmp_path):
    root = create_project(tmp_path / "stream-app", template="vanilla", desktop_only=False,
                          framework_wheel=None, npm_cli=None) / "src-serpens"
    settings = root / "serpens.toml"
    settings.write_text(settings.read_text(encoding="utf-8").replace('["main"]', '["main", "other"]') + """
[runtime]
max_pending_events = 1
""", encoding="utf-8")
    (root / "capabilities.toml").write_text("""
[[capabilities]]
windows = ["main"]
platforms = ["windows", "linux", "macos"]
origin = "app"
[[capabilities.grants]]
permission = "serpens:event-send"
allow = ["work@other"]
[[capabilities.grants]]
permission = "serpens:resource"
allow = ["create", "write", "read", "close"]
[[capabilities.grants]]
permission = "serpens:channel"
allow = ["receive"]
[[capabilities.grants]]
permission = "app:stream"
allow = ["small"]
[[capabilities]]
windows = ["other"]
platforms = ["windows", "linux", "macos"]
origin = "app"
[[capabilities.grants]]
permission = "serpens:event-listen"
allow = ["work"]
[[capabilities.grants]]
permission = "serpens:system-listen"
allow = ["tauri://webview-created"]
""")
    app = App()
    app._bind_desktop(ProjectConfig.load(root))

    @app.command("app.stream", permission="app:stream", scope="scope",
                 params={"scope": str, "channel": str}, with_context=True)
    async def stream(*, scope, channel, context):
        return await context.send(channel, {"result": 7})

    host = native.make_host(root, tmp_path / "profile", native.mode, commands=app.commands, topics=app.topics)

    def invoke(window, command, **args):
        return window.run(f"await window.serpens.invoke('{command}', {json.dumps(args)}).catch(e=>e.message)")

    with native.running(host):
        main, other = host.windows["main"], host.windows["other"]
        assert other.run("""await (async () => {
          window.life = [];
          window.items = [];
          await window.serpens.listen('serpens.system', {event:'tauri://webview-created'}, e=>life.push(e));
          await window.serpens.listen('serpens.event', {event:'work'}, e=>{
            items.push(e); return new Promise(resolve=>window.release=resolve);
          });
          return true;
        })()""")
        host.wait(lambda: other.evaluate("life.length") == 1 and not other.session.unacknowledged_events,
                  "initial creation delivered once")
        assert main.run("""await window.serpens.listen("serpens.event",{event:"work"},()=>{})
            .catch(e=>e.message)""") == "PERMISSION_DENIED"
        for window, route in ((main, "work@*"), (main, "work@main"), (other, "work@other")):
            assert invoke(window, "serpens.event.emit", route=route, body={}) == "PERMISSION_DENIED"
        assert invoke(main, "serpens.event.emit", route="work@other", body={"payload": 42, "source": "other"}) == 1
        host.wait(lambda: other.evaluate("items.length") == 1, "first directed event")
        assert other.evaluate("items[0]") == {"source": "main", "event": "work", "target": "other", "payload": 42}
        assert invoke(main, "serpens.event.emit", route="work@other", body={}) == "BUSY"
        other.reload()
        assert invoke(main, "serpens.event.emit", route="work@other", body={}) == 0
        assert main.run("""await (async () => {
          window.output = [];
          await window.serpens.listen('serpens.channel',{stream:'receive'}, e=>output.push(e));
          return true;
        })()""")
        assert invoke(main, "app.stream", scope="small", channel="export") == 1
        host.wait(lambda: main.evaluate("output.length") == 1, "channel delivery")
        assert main.evaluate("output[0].data.result") == 7
        handle = invoke(main, "serpens.resource", action="create", options={})
        options = {"handle": handle}
        assert invoke(main, "serpens.resource", action="write", options={**options, "data": "YWJj"}) == 3
        assert invoke(main, "serpens.resource", action="read", options=options) == "YWJj"
        assert invoke(other, "serpens.resource", action="read", options=options) == "PERMISSION_DENIED"
        main.reload()
        assert invoke(main, "serpens.resource", action="read", options=options) == "NOT_FOUND"
