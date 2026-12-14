"""GTK and AppKit interactions. Only touch native objects on their owning UI thread."""

from concurrent.futures import Future
import sys

from .base import Refused


def _ui(ctx, callback, *, timeout=5):
    target = ctx.window or ctx.app
    if target is None:
        raise Refused("NO_WINDOW")
    return target.run_on_ui(callback).result(timeout=timeout)


def _gtk():
    import gi

    gi.require_versions({"Gtk": "4.0", "Gdk": "4.0"})
    from gi.repository import Gtk, Gdk, GLib

    return Gtk, Gdk, GLib


def dialog(ctx, kind, spec):
    if sys.platform == "darwin":
        return _ui(ctx, lambda: _mac_dialog(kind, spec), timeout=None)

    answer = Future()

    def show():
        Gtk, _, _ = _gtk()

        def response(panel, status):
            try:
                if kind == "confirm":
                    result = {"accepted": status == Gtk.ResponseType.YES}
                else:
                    file = panel.get_file() if status == Gtk.ResponseType.ACCEPT else None
                    result = {"path": file.get_path() if file else None}
                answer.set_result(result)
            except Exception as exc:
                answer.set_exception(exc)
            finally:
                panel.destroy()

        if kind == "confirm":
            panel = Gtk.MessageDialog(title=spec["title"], text=spec["message"], modal=True,
                                      buttons=Gtk.ButtonsType.YES_NO, message_type=Gtk.MessageType.QUESTION)
        else:
            action = Gtk.FileChooserAction.OPEN if kind == "open" else Gtk.FileChooserAction.SAVE
            panel = Gtk.FileChooserNative.new(spec["title"], None, action, None, None)
            panel.set_modal(True)
        panel.connect("response", response)
        panel.show()
        return panel

    panel = _ui(ctx, show)
    try:
        while not answer.done():
            ctx.check_cancelled()
            try:
                return answer.result(timeout=.1)
            except TimeoutError:
                pass
        return answer.result()
    except BaseException:
        if not answer.done() and ctx.app:
            ctx.app.run_on_ui(panel.destroy)
        raise


def _mac_dialog(kind, spec):
    import AppKit as NS

    if kind == "confirm":
        alert = NS.NSAlert.alloc().init()
        alert.setMessageText_(spec["title"])
        alert.setInformativeText_(spec["message"])
        alert.addButtonWithTitle_("OK")
        alert.addButtonWithTitle_("Cancel")
        return {"accepted": alert.runModal() == NS.NSAlertFirstButtonReturn}
    panel = NS.NSOpenPanel.openPanel() if kind == "open" else NS.NSSavePanel.savePanel()
    panel.setTitle_(spec["title"])
    if kind == "open":
        panel.setAllowsMultipleSelection_(False)
    return {"path": str(panel.URL().path()) if panel.runModal() == NS.NSModalResponseOK else None}


def clipboard(ctx, *, image=False, value=None):
    if sys.platform == "darwin":
        return _ui(ctx, lambda: _mac_clipboard(image, value))

    answer = Future()

    def exchange():
        _, Gdk, GLib = _gtk()
        board = Gdk.Display.get_default().get_clipboard()
        if value is not None:
            mime = "image/png" if image else "text/plain;charset=utf-8"
            payload = GLib.Bytes.new(value if image else value.encode("utf-8"))
            if not board.set_content(Gdk.ContentProvider.new_for_bytes(mime, payload)):
                raise Refused("BUSY")
            answer.set_result(None)
            return

        def receive(source, result, *_):
            try:
                item = source.read_texture_finish(result) if image else source.read_text_finish(result)
                if item is None:
                    raise Refused("EMPTY")
                if image:
                    if item.get_width() * item.get_height() > 1024**2:
                        raise Refused("TOO_LARGE")
                    item = bytes(item.save_to_png_bytes().get_data())
                answer.set_result(item)
            except Refused as exc:
                answer.set_exception(exc)
            except Exception:
                answer.set_exception(Refused("UNAVAILABLE"))

        read = board.read_texture_async if image else board.read_text_async
        read(None, receive)

    _ui(ctx, exchange)
    return answer.result(timeout=5)


def _mac_clipboard(image, value):
    import AppKit as NS
    from Foundation import NSData

    board = NS.NSPasteboard.generalPasteboard()
    kind = NS.NSPasteboardTypePNG if image else NS.NSPasteboardTypeString
    if value is not None:
        item = NSData.dataWithBytes_length_(value, len(value)) if image else value
        board.clearContents()
        put = board.setData_forType_ if image else board.setString_forType_
        if not put(item, kind):
            raise Refused("BUSY")
        return
    item = board.dataForType_(kind) if image else board.stringForType_(kind)
    if image and item is None:
        item = board.dataForType_(NS.NSPasteboardTypeTIFF)
    if item is None:
        raise Refused("EMPTY")
    if len(item) > 8 * 1024**2:
        raise Refused("TOO_LARGE")
    return bytes(item) if image else str(item)
