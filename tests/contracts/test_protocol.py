import json

from serpens.ipc.authority import Authority, Peer
from serpens.ipc.protocol import Command, Session
from serpens.runtime import Runtime
from test_lifecycle import completions


def test_dispatch_uses_registered_command_and_host_identity():
    authority = Authority.parse(b'''
[[capabilities]]
windows = ["editor"]
platforms = ["windows"]
origin = "app"
[[capabilities.grants]]
permission = "doc:open"
allow = ["public"]
''')
    called = []

    def open_document(*, section, slug, scale):
        called.append((section, slug, scale, type(scale)))
        return {"slug": slug}

    commands = {"doc.open": Command("doc:open", "section",
                                    {"section": str, "slug": str, "scale": float}, open_document)}
    with Runtime() as runtime:
        session = Session("brownfield", "test-window", Peer("editor", "windows", "app"), authority, [],
                          commands, {}, runtime)

        def receive(**fields):
            return session.receive(json.dumps({"v": 1, "session": session.id, **fields}))

        assert receive(type="hello")["type"] == "ready"
        assert receive(type="invoke", command="doc.open", id="1",
                       args={"section": "private", "slug": "a", "scale": 1})["error"]["code"] == "PERMISSION_DENIED"
        assert receive(type="invoke", command="doc.open", id="bad",
                       args={"section": "public", "slug": "a", "scale": True})["error"]["code"] == "INVALID_ARGUMENT"
        assert called == []
        assert receive(type="invoke", command="doc.open", id="2",
                       args={"section": "public", "slug": "a", "scale": 1}) is None
        assert session.complete(completions(runtime, 1)[0])["value"] == {"slug": "a"}
        assert called == [("public", "a", 1.0, float)]


def test_slow_subscriber_is_bounded_and_ack_restores_capacity():
    from serpens.ipc.protocol import Topic

    authority = Authority.parse(b'''
[[capabilities]]
windows = ["editor"]
platforms = ["windows"]
origin = "app"
[[capabilities.grants]]
permission = "doc:observe"
allow = ["public"]
''')
    with Runtime() as runtime:
        session = Session(
            "brownfield", "sw", Peer("editor", "windows", "app"), authority, [],
            {}, {"doc.changed": Topic("doc:observe", "section")}, runtime,
        )

        def receive(**fields):
            return session.receive(json.dumps({"v": 1, "session": session.id, **fields}))

        receive(type="hello")
        receive(type="subscribe", id="1", topic="doc.changed", filter={"section": "public"})
        sent = [
            message
            for _ in range(64)
            for message in session.events("doc.changed", {"section": "public"})
        ]
        assert len(sent) == 16
        receive(type="event_ack", id=sent[0]["event_id"])
        receive(type="event_ack", id=sent[0]["event_id"])
        assert len(session.events("doc.changed", {"section": "public"})) == 1
        assert session.events("doc.changed", {"section": "public"}) == []


def test_cancel_and_completion_each_win_only_once():
    authority = Authority.parse(b'''
[[capabilities]]
windows = ["editor"]
platforms = ["windows"]
origin = "app"
[[capabilities.grants]]
permission = "doc:open"
allow = ["public"]
''')
    with Runtime() as runtime:
        session = Session(
            "brownfield", "win", Peer("editor", "windows", "app"), authority, [],
            {"doc.open": Command("doc:open", "section", {"section"}, lambda section: section)},
            {}, runtime,
        )

        def receive(**fields):
            return session.receive(json.dumps({"v": 1, "session": session.id, **fields}))

        receive(type="hello")
        for request in ("1", "2"):
            receive(type="invoke", command="doc.open", id=request, args={"section": "public"})
            completion = completions(runtime, 1)[0]
            if request == "1":
                assert receive(type="cancel", id=request)["error"]["code"] == "CANCELLED"
                assert session.complete(completion) is None
            else:
                assert session.complete(completion)["value"] == "public"
                assert receive(type="cancel", id=request) is None
