from pathlib import Path
import shutil
import json

import pytest


EXAMPLE = Path(__file__).parents[2] / "examples" / "notes"


@pytest.fixture
def app(native, tmp_path):
    mode, loader, report = native
    app = make_app(loader, EXAMPLE, tmp_path, mode)
    try:
        with app:
            yield app
    finally:
        if app.engine_version:
            report["engine"] = app.engine_version
        report["actual_mode"] = app.mode
        report["trace"] = app.trace


def make_app(loader, example, profile, mode=None, *, read=None, with_context=False):
    from serpens.host.windows import WindowsApp
    from serpens.ipc.protocol import Command, Topic
    data = json.loads((example / "notes.json").read_text(encoding="utf-8"))

    def read_note(*, collection, id):
        return data.get(collection, {}).get(id)

    return WindowsApp(
        loader, example, profile, mode,
        commands={"notes.read": Command(
            "notes:read", "collection", {"collection", "id"}, read or read_note, with_context
        )},
        topics={"notes.changed": Topic("notes:observe", "collection")},
    )


def emit_change(app):
    return app.emit("notes.changed", {"collection": "personal"})


def test_command_event_and_unsubscribe(app):
    main = app.windows["main"]
    assert main.run("await window.test.read('personal')") == {"title": "Plan", "body": "Friday"}
    assert main.run("await window.test.subscribe('personal')") is True
    assert emit_change(app) == 1
    assert main.run("await window.test.nextEvent()") == {"collection": "personal"}
    assert main.run("await window.test.unsubscribe()") is True
    assert emit_change(app) == 0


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
    assert main.run("await window.test.subscribe('personal')") is True
    main.evaluate("location.href = 'https://outside.serpens.invalid/'; null")
    assert main.evaluate("location.origin") == "https://app.serpens.invalid"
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


def test_reloads_release_retired_isolation_frame_and_completion_callbacks(app):
    if app.mode != "isolation":
        pytest.skip("Isolation-specific boundary")
    main = app.windows["main"]
    initial_tokens = len(main.events)
    for _ in range(3):
        main.reload()
        assert main.run("await window.test.read('personal')") == {"title": "Plan", "body": "Friday"}
    assert len(main.events) == initial_tokens
    assert len(app.callbacks) <= sum(len(window.events) for window in app.windows.values())


def test_isolation_rejects_plaintext_and_reused_authenticated_message(app):
    if app.mode != "isolation":
        pytest.skip("Isolation-specific boundary")
    main = app.windows["main"]
    main.evaluate("""
        window.addEventListener("message", ({origin, data}) => {
            if (origin === "https://isolation.serpens.invalid" && data?.envelope) {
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
    mode, loader, report = native
    example = shutil.copytree(EXAMPLE, tmp_path / "example")
    if mode == "brownfield":
        app = make_app(loader, example, tmp_path / "profile")
        with app:
            assert app.mode == "brownfield"
            assert app.windows["main"].run("await window.test.read('personal')") == {
                "title": "Plan", "body": "Friday",
            }
    else:
        (example / "serpens.toml").write_text('[security.ipc]\nmode = "isolation"\n', encoding="utf-8")
        app = make_app(loader, example, tmp_path / "configured")
        with app:
            assert app.mode == "isolation"
            assert app.windows["main"].run("await window.test.read('personal')") == {
                "title": "Plan", "body": "Friday",
            }
        report["configured_mode"] = app.mode
        (example / "frame" / "frame.js").unlink()
        app = make_app(loader, example, tmp_path / "profile")
        with pytest.raises(FileNotFoundError, match="Isolation assets"):
            with app:
                pytest.fail("The business bridge opened without its isolation policy.")
        assert app.mode == "isolation"
        assert not any(row["stage"] == "handler" for row in app.trace)
        report["missing_policy"] = "startup_blocked"
    report["engine"] = app.engine_version
    report["actual_mode"] = app.mode
    report["trace"] = app.trace
