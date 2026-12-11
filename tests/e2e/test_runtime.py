from threading import Event

from test_bridge import EXAMPLE, make_app


def test_async_commands_finish_out_of_order_while_the_window_stays_responsive(native, tmp_path):
    from threading import get_ident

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
    from threading import get_ident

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
