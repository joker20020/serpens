from threading import Event, get_ident
import asyncio
import json
import shutil

from test_bridge import EXAMPLE, app, make_app


def test_async_commands_finish_out_of_order_while_the_window_stays_responsive(native, tmp_path):
    mode, loader, report = native
    ui_thread = get_ident()
    started = Event()
    release = Event()

    async def read(*, collection, id):
        import asyncio

        assert get_ident() != ui_thread
        if id == "first":
            started.set()
            while not release.is_set():
                await asyncio.sleep(0.01)
        return {"id": id}

    application = make_app(loader, EXAMPLE, tmp_path, mode, read=read)
    try:
        with application as app:
            main = app.windows["main"]
            main.evaluate("""
                window.finished = [];
                window.test.read('personal', 'first').then(value => window.finished.push(value));
                null
            """)
            app.wait(started.is_set, "first async command entered")
            assert main.run("await window.test.read('personal', 'second')") == {"id": "second"}
            assert main.evaluate("window.finished") == []
            release.set()
            app.wait(lambda: main.evaluate("window.finished.length") == 1, "first async result")
            assert main.evaluate("window.finished") == [{"id": "first"}]
            results = [r["id"] for r in app.trace if r["stage"] == "queued_for_page" and r["operation"] == "result"]
            assert results == ["2", "1"]
    finally:
        release.set()
        report.update(engine=application.engine_version, actual_mode=application.mode, trace=application.trace)


def test_abort_reaches_running_async_handler_and_old_document_result_is_dropped(native, tmp_path):
    import asyncio

    mode, loader, report = native
    entered = Event()
    cancelled = Event()
    started_reload = Event()
    release_reload = Event()

    async def read(*, collection, id):
        if id == "cancel":
            try:
                entered.set()
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        if id == "reload":
            started_reload.set()
            try:
                while not release_reload.is_set():
                    await asyncio.sleep(0.01)
            except asyncio.CancelledError:
                # A late command may still return after its document has gone.
                return {"late": True}
        return {"id": id}

    application = make_app(loader, EXAMPLE, tmp_path, mode, read=read)
    try:
        with application as app:
            main = app.windows["main"]
            main.evaluate("""
                window.controller = new AbortController();
                window.aborted = window.test.read('personal', 'cancel', {signal: controller.signal});
                null
            """)
            app.wait(entered.is_set, "cancel target entered")
            assert main.run("(controller.abort(), await window.aborted)") == "CANCELLED"
            app.wait(cancelled.is_set, "Python cancellation cleanup")
            app.wait(lambda: any(r["stage"] == "cancelled" and r["id"] == "1" for r in app.trace),
                     "native cancellation")
            assert sum(r["stage"] == "queued_for_page" and r["id"] == "1" for r in app.trace) == 1
            main.evaluate("window.test.read('personal', 'reload'); null")
            app.wait(started_reload.is_set, "reload target entered")
            main.reload()
            assert main.run("await window.test.read('personal', 'new')") == {"id": "new"}
            assert not any(r["stage"] == "queued_for_page" and r["id"] == "2" for r in app.trace)
    finally:
        release_reload.set()
        report.update(engine=application.engine_version, actual_mode=application.mode, trace=application.trace)


def test_synchronous_handler_observes_cancel_without_blocking_webview(native, tmp_path):
    mode, loader, report = native
    ui_thread = get_ident()
    entered = Event()
    release = Event()
    observed = Event()

    def read(*, collection, id, context):
        assert get_ident() != ui_thread
        if id == "running":
            entered.set()
            assert release.wait(3)
            if context.cancelled:
                observed.set()
            context.check_cancelled()
        return {"id": id}

    application = make_app(loader, EXAMPLE, tmp_path, mode, read=read, with_context=True)
    try:
        with application as app:
            main = app.windows["main"]
            main.evaluate("""
                window.controller = new AbortController();
                window.first = window.test.read('personal', 'running', {signal: controller.signal});
                null
            """)
            app.wait(entered.is_set, "thread-pool handler entry")
            assert main.run("await window.test.read('personal', 'independent')") == {"id": "independent"}
            assert main.run("(controller.abort(), await window.first)") == "CANCELLED"
            release.set()
            app.wait(observed.is_set, "cooperative cancellation")
            assert sum(row["stage"] == "queued_for_page" and row["id"] == "1" for row in app.trace) == 1
    finally:
        release.set()
        report.update(engine=application.engine_version, actual_mode=application.mode, trace=application.trace)


def test_window_proxy_and_document_owned_resources(native, tmp_path):
    import ctypes as c
    from ctypes import wintypes as w

    from serpens.host.win32 import api, get_window_text, user

    mode, loader, report = native
    example = shutil.copytree(EXAMPLE, tmp_path / "example")
    capabilities = example / "capabilities.toml"
    capabilities.write_text(
        capabilities.read_text(encoding="utf-8").replace('windows = ["main"]', 'windows = ["main", "settings"]'),
        encoding="utf-8",
    )
    released = Event()
    release_threads = []
    ui_thread = get_ident()

    def cleanup():
        release_threads.append(get_ident())
        released.set()

    async def read(*, collection, id, context):
        if id == "open":
            await asyncio.wrap_future(context.window.set_title("Serpens resource demo"))
            await asyncio.wrap_future(context.app.emit("notes.changed", {"collection": collection}))
            return {"handle": context.resources.add(["a", "b", "c"], on_close=cleanup)}
        try:
            return context.resources.page(id, 1, 2)
        except KeyError:
            return {"missing": True}

    application = make_app(loader, example, tmp_path / "profile", mode, read=read, with_context=True)
    try:
        with application as app:
            main, settings = app.windows["main"], app.windows["settings"]
            assert main.run("await window.test.subscribe('personal')") is True
            handle = json.dumps(main.run("await window.test.read('personal', 'open')")["handle"])
            assert main.run("await window.test.nextEvent()") == {"collection": "personal"}
            title = c.create_unicode_buffer(100)
            get_window_text(main.hwnd, title, len(title))
            assert title.value == "Serpens resource demo"
            assert main.run(f"await window.test.read('personal', {handle})") == {
                "items": ["b", "c"], "next": None,
            }
            assert settings.run(f"await window.test.read('personal', {handle})") == {"missing": True}
            old_bounds = main.bounds
            resize = api(
                user, "SetWindowPos", w.BOOL, w.HWND, w.HWND, c.c_int, c.c_int,
                c.c_int, c.c_int, w.UINT,
            )
            assert resize(main.hwnd, None, 0, 0, 800, 600, 0x0006)
            app.wait(lambda: main.bounds != old_bounds, "WebView2 resize")
            post = api(user, "PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
            assert post(main.hwnd, 0x0010, 0, 0)  # WM_CLOSE
            app.wait(lambda: "main" not in app.windows, "native window close")
            app.wait(released.is_set, "native document resource cleanup")
            assert len(release_threads) == 1 and release_threads[0] != ui_thread
            assert settings.run(f"await window.test.read('personal', {handle})") == {"missing": True}
    finally:
        report.update(engine=application.engine_version, actual_mode=application.mode, trace=application.trace)


def test_sdk_deadline_and_abort_work_before_handshake(app):
    main = app.windows["main"]
    results = main.run("""await (async () => {
        const { Bridge } = await import('https://sdk.serpens.invalid/bridge.js');
        const waiting = new Bridge();
        const args = {collection: 'personal', id: '42'};
        const controller = new AbortController();
        const abort = waiting.invoke('notes.read', args, {signal: controller.signal})
            .catch(error => error.message);
        const timeout = waiting.invoke('notes.read', args, {timeoutMs: 30})
            .catch(error => error.message);
        controller.abort();
        return await Promise.all([abort, timeout]);
    })()""")
    assert results == ["CANCELLED", "IPC_TIMEOUT"]
    assert not any(row["stage"] == "handler" for row in app.trace)


def test_close_during_controller_creation_leaves_other_window_running(native, tmp_path, monkeypatch):
    from serpens.host.win32 import destroy_window
    from serpens.host.windows import Window

    mode, loader, report = native
    start = Window.start

    def start_and_close_first(window):
        start(window)
        if window.label == "main":
            assert destroy_window(window.hwnd)

    monkeypatch.setattr(Window, "start", start_and_close_first)
    application = make_app(loader, EXAMPLE, tmp_path, mode)
    try:
        with application as host:
            assert list(host.windows) == ["settings"]
            assert host.windows["settings"].run("await window.test.read('personal')") == "PERMISSION_DENIED"
    finally:
        report.update(engine=application.engine_version, actual_mode=application.mode, trace=application.trace)
