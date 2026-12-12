from threading import Event, get_ident
import asyncio
import json
import shutil

import pytest

from test_bridge import EXAMPLE, app, make_app


def test_async_commands_finish_out_of_order_while_the_window_stays_responsive(native, tmp_path):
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

    application = make_app(native, EXAMPLE, tmp_path, native.mode, read=read)
    try:
        with native.running(application) as app:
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


def test_abort_reaches_running_async_handler_and_old_document_result_is_dropped(native, tmp_path):
    import asyncio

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

    application = make_app(native, EXAMPLE, tmp_path, native.mode, read=read)
    try:
        with native.running(application) as app:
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


def test_synchronous_handler_observes_cancel_without_blocking_webview(native, tmp_path):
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

    application = make_app(native, EXAMPLE, tmp_path, native.mode, read=read, with_context=True)
    try:
        with native.running(application) as app:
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


def win32_title(window):
    import ctypes as c
    from serpens.host.win32 import get_window_text

    title = c.create_unicode_buffer(100)
    get_window_text(window.hwnd, title, len(title))
    return title.value


def test_win32_caption_and_resize_border_accept_mouse_input(native_windows, tmp_path):
    import ctypes as c
    from ctypes import wintypes as w
    from serpens.host.win32 import api, user, window_dpi

    send = api(user, "SendMessageW", c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    post = api(user, "PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    get_rect = api(user, "GetWindowRect", w.BOOL, w.HWND, c.POINTER(w.RECT))
    to_screen = api(user, "ClientToScreen", w.BOOL, w.HWND, c.POINTER(w.POINT))
    is_minimized = api(user, "IsIconic", w.BOOL, w.HWND)
    is_maximized = api(user, "IsZoomed", w.BOOL, w.HWND)
    app = make_app(native_windows, EXAMPLE, tmp_path, native_windows.mode, visible=True)
    with native_windows.running(app):
        window = app.windows["main"]
        bounds = w.RECT()
        client = w.POINT()
        assert get_rect(window.hwnd, c.byref(bounds))
        assert to_screen(window.hwnd, c.byref(client))
        scale = window_dpi(window.hwnd) / 96
        assert window.evaluate("devicePixelRatio") == pytest.approx(scale)

        def hit(x, y):
            point = (x & 0xffff) | ((y & 0xffff) << 16)
            return send(window.hwnd, 0x0084, 0, point)  # WM_NCHITTEST

        title_y = (bounds.top + client.y) // 2
        assert hit((bounds.left + bounds.right) // 2, title_y) == 2  # HTCAPTION
        assert hit(bounds.right - 2, (bounds.top + bounds.bottom) // 2) == 11  # HTRIGHT
        controls = {hit(x, title_y) for x in range(bounds.right - round(200 * scale), bounds.right, 3)}
        assert {8, 9, 20} <= controls  # HTMINBUTTON, HTMAXBUTTON, HTCLOSE

        for command, condition, description in (
            (0xF030, lambda: is_maximized(window.hwnd), "maximize"),
            (0xF020, lambda: is_minimized(window.hwnd), "minimize"),
            (0xF120, lambda: not is_minimized(window.hwnd), "restore"),
            (0xF060, lambda: "main" not in app.windows, "close"),
        ):
            assert post(window.hwnd, 0x0112, command, 0)  # WM_SYSCOMMAND
            app.wait(condition, description)


def resize_and_close_win32(app, window):
    import ctypes as c
    from ctypes import wintypes as w
    from serpens.host.win32 import api, user

    old_bounds = window.bounds
    resize = api(
        user, "SetWindowPos", w.BOOL, w.HWND, w.HWND, c.c_int, c.c_int,
        c.c_int, c.c_int, w.UINT,
    )
    assert resize(window.hwnd, None, 0, 0, 800, 600, 0x0006)
    app.wait(lambda: window.bounds != old_bounds, "WebView2 resize")
    post = api(user, "PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    assert post(window.hwnd, 0x0010, 0, 0)  # WM_CLOSE


def resize_and_close_gtk(app, window):
    app.wait(lambda: window.widget.get_width() > 0, "GTK window allocation")
    old_width = window.evaluate("window.innerWidth")
    window.widget.set_default_size(800, 600)
    app.wait(lambda: window.evaluate("window.innerWidth") != old_width, "WebKitGTK resize")
    window.widget.close()


def test_window_proxy_and_document_owned_resources(native, tmp_path):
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

    application = make_app(
        native, example, tmp_path / "profile", native.mode, read=read, with_context=True,
        visible=native.platform == "linux",
    )
    with native.running(application) as app:
        main, settings = app.windows["main"], app.windows["settings"]
        assert main.run("await window.test.subscribe('personal')") is True
        handle = json.dumps(main.run("await window.test.read('personal', 'open')")["handle"])
        assert main.run("await window.test.nextEvent()") == {"collection": "personal"}
        title = win32_title(main) if native.platform == "windows" else main.widget.get_title()
        assert title == "Serpens resource demo"
        assert main.run(f"await window.test.read('personal', {handle})") == {
            "items": ["b", "c"], "next": None,
        }
        assert settings.run(f"await window.test.read('personal', {handle})") == {"missing": True}
        if native.platform == "windows":
            resize_and_close_win32(app, main)
        else:
            resize_and_close_gtk(app, main)
        app.wait(lambda: "main" not in app.windows, "native window close")
        app.wait(released.is_set, "native document resource cleanup")
        assert len(release_threads) == 1 and release_threads[0] != ui_thread
        assert settings.run(f"await window.test.read('personal', {handle})") == {"missing": True}


def test_sdk_deadline_and_abort_work_before_handshake(app):
    main = app.windows["main"]
    results = main.run("""await (async () => {
        const notes = document.querySelector('script[type=module]').src;
        const { Bridge } = await import(new URL('bridge.js', notes).href);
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


def test_close_during_controller_creation_leaves_other_window_running(native_windows, tmp_path, monkeypatch):
    from serpens.host.win32 import destroy_window
    from serpens.host.windows import Window

    start = Window.start

    def start_and_close_first(window):
        start(window)
        if window.label == "main":
            assert destroy_window(window.hwnd)

    monkeypatch.setattr(Window, "start", start_and_close_first)
    application = make_app(native_windows, EXAMPLE, tmp_path, native_windows.mode)
    with native_windows.running(application) as host:
        assert list(host.windows) == ["settings"]
        assert host.windows["settings"].run("await window.test.read('personal')") == "PERMISSION_DENIED"
