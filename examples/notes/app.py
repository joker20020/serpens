from serpens import App


def create_app() -> App:
    return App()


def verify_release(host):
    """Exercise the installed application through its actual WebView bridge."""
    from pathlib import Path
    import sys

    import numpy

    main, settings = host.windows["main"], host.windows["settings"]
    if main.run("await window.test.read('personal')") != {"title": "Plan", "body": "Friday"}:
        raise RuntimeError("Installed notes plugin did not read its packaged data")
    if settings.run("await window.test.read('personal')") != "PERMISSION_DENIED":
        raise RuntimeError("The settings window received a protected note")
    if main.run("await window.test.read('private', '43')") != "PERMISSION_DENIED":
        raise RuntimeError("The main window escaped its collection scope")
    if settings.run("await window.test.subscribe('personal')") != "PERMISSION_DENIED":
        raise RuntimeError("The settings window subscribed to protected notes")
    if host.emit("notes.changed", {"collection": "personal"}) != 0:
        raise RuntimeError("A denied subscription received an event")
    before_policy = len(host.trace)
    expected = "ISOLATION_DENIED" if host.mode == "isolation" else "NOT_FOUND"
    if main.run("await window.test.read('personal', 'policy-denied')") != expected:
        raise RuntimeError("The installed mode did not enforce its policy")
    policy_rows = list(host.trace)[before_policy:]
    if host.mode == "isolation" and any(row["operation"] in {"notes:read", "notes.read"} for row in policy_rows):
        raise RuntimeError("A request denied by the isolation policy reached the Python command router")
    if main.run("await window.test.subscribe('personal')") is not True:
        raise RuntimeError("Installed app could not subscribe")
    if (main.run("await window.test.unsubscribe()") is not True
            or host.emit("notes.changed", {"collection": "personal"}) != 0):
        raise RuntimeError("An unsubscribed window remained subscribed")
    if main.run("await window.test.subscribe('personal')") is not True:
        raise RuntimeError("Installed app could not subscribe")
    if (host.emit("notes.changed", {"collection": "personal"}) != 1
            or main.run("await window.test.nextEvent()") != {"collection": "personal"}):
        raise RuntimeError("An installed app event reached the wrong window or failed to arrive")
    url = main.evaluate("location.href")
    main.evaluate("location.href = 'https://outside.serpens.invalid/'; null")
    if main.evaluate("location.href") != url:
        raise RuntimeError("An external document replaced the installed app page")
    session = main.session.id
    main.reload()
    if main.session.id == session or host.emit("notes.changed", {"collection": "personal"}) != 0:
        raise RuntimeError("A retired document subscription survived reload")
    denied = {(row["session"], row["id"]) for row in host.trace if row["stage"] == "denied"}
    if len(denied) != 3 or any(
        (row["session"], row["id"]) in denied for row in host.trace if row["stage"] in {"handler", "worker_spawn"}
    ):
        raise RuntimeError("A denied request escaped the Python permission boundary")
    started = {row["task"] for row in host.trace if row["stage"] == "worker_spawn"}
    ended = {row["task"] for row in host.trace if row["stage"] == "worker_exit"}
    if not started or started != ended or host.runtime.workers.active_pids():
        raise RuntimeError("Enable process_commands for notes.read to verify installed worker cleanup")
    if not Path(numpy.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()):
        raise RuntimeError("NumPy loaded from outside the private interpreter")
    if int(numpy.dot(numpy.arange(4), numpy.arange(4))) != 14:
        raise RuntimeError("Installed NumPy native calculation failed")
    return {"plugin": "notes", "permissions": "passed", "denied": len(denied), "policy_result": expected,
            "worker": "reaped", "numpy": numpy.__version__}
