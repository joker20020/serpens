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
    if main.run("await window.test.subscribe('personal')") is not True:
        raise RuntimeError("Installed app could not subscribe")
    if (host.emit("notes.changed", {"collection": "personal"}) != 1
            or main.run("await window.test.nextEvent()") != {"collection": "personal"}):
        raise RuntimeError("An installed app event reached the wrong window or failed to arrive")
    main.reload()
    if host.emit("notes.changed", {"collection": "personal"}) != 0:
        raise RuntimeError("A retired document subscription survived reload")
    started = {row["task"] for row in host.trace if row["stage"] == "worker_spawn"}
    ended = {row["task"] for row in host.trace if row["stage"] == "worker_exit"}
    if not started or started != ended or host.runtime.workers.active_pids():
        raise RuntimeError("Enable process_commands for notes.read to verify installed worker cleanup")
    if not Path(numpy.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()):
        raise RuntimeError("NumPy loaded from outside the private interpreter")
    if int(numpy.dot(numpy.arange(4), numpy.arange(4))) != 14:
        raise RuntimeError("Installed NumPy native calculation failed")
    return {"plugin": "notes", "permissions": "passed", "worker": "reaped", "numpy": numpy.__version__}
