from pathlib import Path
import shutil
import json

import pytest


EXAMPLE = Path(__file__).parents[2] / "examples" / "notes"


@pytest.fixture
def app(native, tmp_path):
    with native.running(make_app(native, EXAMPLE, tmp_path, native.mode)) as host:
        yield host


def make_app(native, example, profile, mode=None, *, read=None, with_context=False, visible=False):
    from serpens.ipc.protocol import Command, Topic
    data = json.loads((example / "notes.json").read_text(encoding="utf-8"))

    def read_note(*, collection, id):
        return data.get(collection, {}).get(id)

    return native.make_host(
        example, profile, mode, visible=visible,
        commands={"notes.read": Command(
            "notes:read", "collection", {"collection", "id"}, read or read_note, with_context
        )},
        topics={"notes.changed": Topic("notes:observe", "collection")},
    )


def emit_change(app):
    return app.emit("notes.changed", {"collection": "personal"})


def assert_personal_event(host, main):
    # A successful send only queues the event. WebKit's evaluation callback
    # can run before the isolated document finishes dispatching the listener.
    session = main.session
    host.wait(lambda: not session.unacknowledged_events, "notes.changed handler acknowledgement")
    assert main.session is session and session.ready
    assert main.run("await window.test.nextEvent()") == {"collection": "personal"}


def test_command_event_and_unsubscribe(app):
    main = app.windows["main"]
    assert main.run("await window.test.read('personal')") == {"title": "Plan", "body": "Friday"}
    assert main.run("await window.test.subscribe('personal')") is True
    assert emit_change(app) == 1
    assert_personal_event(app, main)
    assert main.run("await window.test.unsubscribe()") is True
    assert emit_change(app) == 0


def test_windows_commands_start_before_navigation_completes(native_windows, tmp_path, monkeypatch):
    from serpens.host.windows import Window

    # WebView2 can finish parsing and running the SDK while waiting for page assets.
    monkeypatch.setattr(Window, "navigated", lambda *_: None)
    with native_windows.running(make_app(native_windows, EXAMPLE, tmp_path, native_windows.mode)) as host:
        assert host.windows["main"].run("await window.test.read('personal')") == {"title": "Plan", "body": "Friday"}


def test_window_and_scope_boundaries(app):
    main, settings = app.windows["main"], app.windows["settings"]
    assert settings.run("await window.test.read('personal')") == "PERMISSION_DENIED"
    assert main.run("await window.test.read('private')") == "PERMISSION_DENIED"
    assert settings.run("await window.test.subscribe('personal')") == "PERMISSION_DENIED"
    assert emit_change(app) == 0
    assert not any(event["stage"] == "handler" for event in app.trace)


def test_external_navigation_and_document_reload(app):
    main = app.windows["main"]
    old_session = main.session.id
    original_url = main.evaluate("location.href")
    assert main.run("await window.test.subscribe('personal')") is True
    main.evaluate("location.href = 'https://outside.serpens.invalid/'; null")
    if hasattr(main, "rejected_navigation_count"):
        app.wait(lambda: main.rejected_navigation_count > 0, "host navigation rejection")
    assert main.evaluate("location.href") == original_url
    assert main.session.id == old_session
    assert main.run("await window.test.read('personal')")["title"] == "Plan"
    main.reload()
    assert main.session.id != old_session
    assert emit_change(app) == 0
    assert main.run("await window.test.read('personal')") == {"title": "Plan", "body": "Friday"}


def test_isolation_can_restrict_an_authorized_command(app):
    main = app.windows["main"]
    result = main.run("await window.test.read('personal', 'policy-denied')")
    hits = [event for event in app.trace if event["stage"] == "handler"]
    if app.mode == "isolation":
        assert result == "ISOLATION_DENIED"
        assert not hits
        assert not any(event["operation"] == "notes:read" for event in app.trace)
    else:
        assert result == "NOT_FOUND"
        assert len(hits) == 1


def test_isolation_frame_rejects_parent_dom_access(app):
    if app.mode != "isolation":
        pytest.skip("Isolation-specific boundary")
    assert app.windows["main"].evaluate(
        "document.querySelector('#serpens-isolation').contentDocument === null"
    )


def test_removing_isolation_frame_revokes_the_document_session(app):
    if app.mode != "isolation":
        pytest.skip("Isolation-specific boundary")
    main = app.windows["main"]
    assert main.run("await window.test.subscribe('personal')") is True
    main.evaluate("document.querySelector('#serpens-isolation').remove(); null")
    app.wait(lambda: main.session is None, "isolation session revocation")
    assert emit_change(app) == 0
    main.reload()
    assert main.run("await window.test.read('personal')") == {"title": "Plan", "body": "Friday"}


def test_reloads_release_retired_isolation_frame_and_completion_callbacks(native, app):
    if app.mode != "isolation":
        pytest.skip("Isolation-specific boundary")
    main = app.windows["main"]
    initial_tokens = len(main.events)
    for _ in range(3):
        if native.platform == "linux":
            app.wait(lambda: main.pending_receive is not None, "idle WebKitGTK receive")
            retired_receive = main.pending_receive
        main.reload()
        assert main.run("await window.test.read('personal')") == {"title": "Plan", "body": "Friday"}
        if native.platform == "linux":
            app.wait(lambda: main.pending_receive is not None, "new document receive")
            assert main.pending_receive is not retired_receive
    assert len(main.events) == initial_tokens
    if native.platform == "windows":
        assert len(app.callbacks) <= sum(len(window.events) for window in app.windows.values())


def test_isolation_rejects_plaintext_and_reused_authenticated_message(app):
    if app.mode != "isolation":
        pytest.skip("Isolation-specific boundary")
    main = app.windows["main"]
    main.evaluate("""
        window.addEventListener("message", ({source, data}) => {
            if (source === document.querySelector("#serpens-isolation").contentWindow &&
                data?.transport === "serpens" && data.envelope) {
                window.lastEnvelope = data.envelope;
            }
        });
        null;
    """)
    assert main.run("await window.test.read('personal')") == {"title": "Plan", "body": "Friday"}
    main.evaluate("""
        chrome.webview.postMessage(window.lastEnvelope);
        chrome.webview.postMessage({
            v: 1, type: "invoke", session: window.lastEnvelope.session, id: "plaintext",
            command: "notes.read", args: {collection: "personal", id: "42"}
        });
        null;
    """)
    app.wait(lambda: sum(row["stage"] == "envelope_rejected" for row in app.trace) == 2,
             "two envelope rejections")
    assert sum(row["stage"] == "handler" for row in app.trace) == 1
    envelope = main.evaluate("window.lastEnvelope")
    app.windows["settings"].evaluate(f"chrome.webview.postMessage({json.dumps(envelope)}); null")
    app.wait(lambda: any(
        row["stage"] == "envelope_rejected" and row["window"] == "settings" for row in app.trace
    ), "cross-window envelope rejection")
    main.reload()
    main.evaluate(f"chrome.webview.postMessage({json.dumps(envelope)}); null")
    app.wait(lambda: sum(
        row["stage"] == "envelope_rejected" and row["window"] == "main" for row in app.trace
    ) == 3, "old document envelope rejection")
    assert sum(row["stage"] == "handler" for row in app.trace) == 1


def test_configured_mode_and_missing_isolation_assets(native, tmp_path):
    example = shutil.copytree(EXAMPLE, tmp_path / "example")
    if native.mode == "brownfield":
        with native.running(make_app(native, example, tmp_path / "profile")) as app:
            assert app.mode == "brownfield"
            assert app.windows["main"].run("await window.test.read('personal')") == {
                "title": "Plan", "body": "Friday",
            }
    else:
        (example / "serpens.toml").write_text('[security.ipc]\nmode = "isolation"\n', encoding="utf-8")
        with native.running(make_app(native, example, tmp_path / "configured")) as app:
            assert app.mode == "isolation"
            assert app.windows["main"].run("await window.test.read('personal')") == {
                "title": "Plan", "body": "Friday",
            }
        native.report["configured_mode"] = app.mode
        (example / "frame" / "frame.js").unlink()
        app = None
        with pytest.raises(FileNotFoundError, match="Isolation assets"):
            app = make_app(native, example, tmp_path / "profile")
            with app:
                pytest.fail("The business bridge opened without its isolation policy.")
        if app is not None:
            assert app.mode == "isolation"
            assert not any(row["stage"] == "handler" for row in app.trace)
        native.report["missing_policy"] = "startup_blocked"


def test_configured_origins_keep_ipc_bound_to_the_project(native, tmp_path):
    project = shutil.copytree(EXAMPLE, tmp_path / "custom")
    config = project / "serpens.toml"
    original = config.read_text(encoding="utf-8")
    config.write_text(original.replace("[app]", "[app]\nwidth = 820\nheight = 590") + """
[security.origins]
app_host = "ui.sample.invalid"
sdk_host = "bridge.sample.invalid"
isolation_host = "policy.sample.invalid"
""", encoding="utf-8")
    sdk = project / "sdk/bridge.js"
    source = sdk.read_bytes()
    with native.running(make_app(native, project, tmp_path / "profile", native.mode)) as host:
        main = host.windows["main"]
        scheme = "https" if native.platform == "windows" else "serpens"
        url = f"{scheme}://ui.sample.invalid/index.html"
        assert main.evaluate("location.href") == url
        assert main.evaluate("document.querySelector('script[src]').src").startswith(
            f"{scheme}://bridge.sample.invalid/"
        )
        if native.mode == "isolation":
            assert main.evaluate("document.querySelector('#serpens-isolation').src").startswith(
                f"{scheme}://policy.sample.invalid/index.html"
            )
        assert main.run("await window.test.read('personal')")["title"] == "Plan"
        assert main.run("await window.test.read('private')") == "PERMISSION_DENIED"
        previous = main.session
        main.evaluate(f"location.href = '{scheme}://app.serpens.invalid/index.html'; null")
        if native.platform == "windows":
            host.wait(lambda: main.rejected_navigation_count > 0, "unconfigured navigation rejection")
        assert main.evaluate("location.href") == url
        assert main.session is previous
        assert main.run("await window.test.read('private')") == "PERMISSION_DENIED"
        main.reload()
        assert main.run("await window.test.read('personal')")["title"] == "Plan"
    assert sdk.read_bytes() == source
