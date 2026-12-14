"""Real scoped activation delivery, including a document retired before its ACK."""

from serpens import App
from serpens.activation import Inbox, parse_open
from serpens.config import ProjectConfig
from serpens.scaffold import create_project


def test_activation_waits_for_authorized_subscription(native_windows, tmp_path):
    native = native_windows
    project = create_project(tmp_path / "activation", template="vanilla", desktop_only=False,
                             framework_wheel=None, npm_cli=None) / "src-serpens"
    settings = project / "serpens.toml"
    settings.write_text(settings.read_text(encoding="utf-8").replace('["main"]', '["main", "menu"]') + """
[app.activation]
restore = false
[[build.protocols]]
id = "view"
schemes = ["test-activation"]
hosts = ["open"]
[[build.file_associations]]
id = "note"
name = "Note"
extensions = ["note"]
""", encoding="utf-8")
    (project / "capabilities.toml").write_text("""
[[capabilities]]
windows = ["main"]
platforms = ["windows"]
origin = "app"
[[capabilities.grants]]
permission = "serpens:open-url"
allow = ["view"]
[[capabilities.grants]]
permission = "serpens:open-file"
allow = ["note"]
""")
    config = ProjectConfig.load(project)
    app = App()
    app._bind_desktop(config)
    host = native.make_host(project, tmp_path / "profile", native.mode, commands=app.commands, topics=app.topics)
    url = "test-activation://open/?q=%E4%B8%AD%20a"
    with Inbox(config.activation) as inbox, native.running(host):
        host.activation = inbox
        assert inbox.enqueue(parse_open(config, ["url", url]))
        main, menu = host.windows["main"], host.windows["menu"]
        for page, route in ((menu, "view"), (main, "wrong")):
            assert page.run(f"""await window.serpens.listen("serpens.activation.url",
                {{route: "{route}"}}, () => {{}}).catch(e => e.message)""") == "PERMISSION_DENIED"
        assert len(inbox.pending()) == 1
        script = """await (async () => {
            window.received = [];
            await window.serpens.listen("serpens.activation.url", {route: "view"}, event => {
                window.received.push(event);
                return HOLD;
            });
            return true;
        })()"""
        assert main.run(script.replace("HOLD", "new Promise(() => {})"))
        host.wait(lambda: main.evaluate("window.received.length") == 1, "first delivery")
        first = main.evaluate("window.received[0]")
        assert first["value"] == url
        main.reload()
        assert main.run(script.replace("HOLD", "null"))
        host.wait(lambda: not inbox.pending(), "delivery to replacement document and acknowledgement")
        assert main.evaluate("window.received") == [first]
        assert not menu.session.unacknowledged_events
        assert inbox.enqueue(parse_open(config, ["url", url]))
        host.wait(lambda: not inbox.pending(), "second user request")
        assert main.evaluate("window.received[1].requestId") != first["requestId"]
        assert main.run("""await window.serpens.listen("serpens.activation.file", {route: "note"},
            event => window.received.push(event)).then(() => true)""")
        file = tmp_path / "编辑 01.test.note"
        file.touch()
        assert inbox.enqueue(parse_open(config, ["file", str(file), str(file)]))
        host.wait(lambda: not inbox.pending(), "multiple file deliveries")
        assert main.evaluate("window.received.slice(2).map(e => e.value)") == [str(file)] * 2
        assert not main.session.unacknowledged_events and not main.session.event_receipts
