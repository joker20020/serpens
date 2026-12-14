import base64
from types import SimpleNamespace

import pytest

from serpens.ipc.authority import Authority, Capability, Grant, Peer
from serpens.ipc.desktop import resource, CHUNK
from serpens.ipc.protocol import Session, Topic
from serpens.resources import Resources
from serpens.runtime import Runtime


@pytest.mark.parametrize("event", """window-created close-requested destroyed webview-created
resize move scale-change theme-changed focus blur suspended resumed
drag-enter drag-over drag-drop drag-leave""".split())
def test_system_event_requires_subscription_and_authority(event):
    name = "tauri://" + event
    target = Peer("main", "windows", "app")
    grant = Grant("serpens:system-listen", frozenset([name]), frozenset())
    policy = Authority((Capability(frozenset(["main"]), frozenset(["windows"]), "app", (grant,)),))
    messages = []
    runtime = Runtime()
    session = Session("brownfield", "main", target, policy, [], {},
                      {"serpens.system": Topic(grant.permission, "event")}, runtime, sender=messages.append)
    try:
        session.ready = True
        assert session.system_event(event) == 0
        session.subscriptions["test"] = "serpens.system", name
        assert session.system_event(event, {"value": 7}) == 1
        assert messages[0]["payload"] == {"event": name, "source": "main", "payload": {"value": 7}}
        session.authority = Authority(())
        assert session.system_event(event) == 0
    finally:
        session.close()
        assert not runtime.documents
        runtime.close()


def test_document_buffer_limits_and_image():
    ctx = SimpleNamespace(check_cancelled=lambda: None, resources=Resources())
    handle = resource(context=ctx, action="create", options={})

    def call(action, **options):
        return resource(context=ctx, action=action, options={"handle": handle, **options})

    assert call("write", data=base64.b64encode(bytes(CHUNK + 1)).decode()) is None
    assert call("write", data="AQIDBA==") == 4
    assert call("image", width=1, height=2) is None
    assert call("image", width=1, height=1)["size"] == {"width": 1, "height": 1}
    assert call("write", offset=4, data="AA==") is None
    assert call("read") == "AQIDBA=="
    assert call("close")
    assert call("read") is None
