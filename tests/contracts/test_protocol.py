import json

from serpens.ipc.authority import Authority, Peer
from serpens.ipc.protocol import Command, Session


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

    def open_document(*, section, slug):
        called.append((section, slug))
        return {"slug": slug}

    commands = {"doc.open": Command("doc:open", "section", {"section", "slug"}, open_document)}
    session = Session("brownfield", "test-window", Peer("editor", "windows", "app"), authority, [],
                      commands, {})

    def receive(**fields):
        return session.receive(json.dumps({"v": 1, "session": session.id, **fields}))

    assert receive(type="hello")["type"] == "ready"
    assert receive(type="invoke", command="doc.open", id="1",
                   args={"section": "private", "slug": "a"})["error"]["code"] == "PERMISSION_DENIED"
    assert called == []
    assert receive(type="invoke", command="doc.open", id="2",
                   args={"section": "public", "slug": "a"})["value"] == {"slug": "a"}
    assert called == [("public", "a")]
