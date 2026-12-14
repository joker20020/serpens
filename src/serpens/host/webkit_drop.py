"""File-only drop sessions shared by GTK4 and AppKit.

Do not import either UI toolkit at module load. GDK backend selection belongs to
LinuxApp, and the AppKit view subclass is only needed for authorized documents.
"""

from functools import lru_cache
from pathlib import PurePosixPath

from serpens.ipc.authority import Peer


def permissions(window):
    peer = Peer(window.label, window.platform, "app")
    return frozenset(kind for kind in ("enter", "over", "leave", "drop")
                     if window.app.authority.allows(peer, "serpens:system-listen", "tauri://drag-" + kind))


def paths(values):
    result = []
    remaining = 4000
    for value in values:
        if not isinstance(value, str) or "\0" in value or not PurePosixPath(value).is_absolute():
            continue
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            continue
        if len(value) > remaining:
            break
        result.append(value)
        remaining -= len(value)
        if len(result) == 32:
            break
    return result


class FileDrop:
    def __init__(self, window, allowed):
        self.window, self.allowed = window, allowed
        self.reset()

    def reset(self):
        self.session = self.position = None
        self.entered = False

    def begin(self, x, y, scale):
        self.reset()
        if self.window.ready:
            self.session = self.window.session
            self.move(x, y, scale)
        return self.active

    @property
    def active(self):
        return self.session is not None and self.window.session is self.session and self.window.ready

    def move(self, x, y, scale):
        self.position = {"x": round(x * scale), "y": round(y * scale)}
        if self.entered:
            self.emit("over", {"position": self.position})

    def emit(self, kind, payload):
        if self.active and kind in self.allowed:
            return bool(self.session.system_event("drag-" + kind, payload))
        return False

    def loaded(self, files):
        if self.active and not self.entered and files:
            self.entered = True
            self.emit("enter", {"position": self.position, "paths": files})

    def drop(self, files, x, y, scale):
        try:
            if not files or not self.active:
                return False
            self.position = {"x": round(x * scale), "y": round(y * scale)}
            self.loaded(files)
            return self.emit("drop", {"position": self.position, "paths": files})
        finally:
            self.reset()

    def leave(self):
        if self.entered:
            self.emit("leave", {})
        self.reset()


class GtkDrop(FileDrop):
    def __init__(self, window, allowed):
        super().__init__(window, allowed)
        gtk, gdk = window.app.Gtk, window.app.Gdk
        self.copy = gdk.DragAction.COPY
        self.none = gdk.DragAction(0)
        self.target = gtk.DropTarget.new(gdk.FileList.__gtype__, self.copy)
        self.target.set_propagation_phase(gtk.PropagationPhase.CAPTURE)
        self.target.set_preload(True)
        window.listen(self.target, "enter", self.on_enter, self.none)
        window.listen(self.target, "motion", self.on_motion, self.none)
        window.listen(self.target, "notify::value", self.on_value)
        window.listen(self.target, "drop", self.on_drop, False)
        window.listen(self.target, "leave", lambda _: self.leave())
        window.view.add_controller(self.target)

    @staticmethod
    def files(value):
        if value is None:
            return []
        if hasattr(value, "get_boxed"):
            value = value.get_boxed()
        if not hasattr(value, "get_files"):
            return []
        return paths(file.get_path() for file in value.get_files() if file.is_native())

    def on_enter(self, target, x, y):
        if not self.begin(x, y, self.window.view.get_scale_factor()):
            return self.none
        self.on_value(target, None)
        return self.copy

    def on_value(self, target, _property):
        # With preload, GTK can deliver the file list before or after ::enter.
        if self.active and not self.entered:
            self.loaded(self.files(target.get_value()))

    def on_motion(self, target, x, y):
        if not self.active:
            return self.none
        self.move(x, y, self.window.view.get_scale_factor())
        return self.copy

    def on_drop(self, target, value, x, y):
        return self.drop(self.files(value), x, y, self.window.view.get_scale_factor())

    def close(self):
        self.reset()
        self.window.view.remove_controller(self.target)


def attach_gtk(window):
    allowed = permissions(window)
    if allowed:
        window.file_drop = GtkDrop(window, allowed)


def cocoa_paths(sender, foundation, file_type):
    def files():
        for item in sender.draggingPasteboard().pasteboardItems() or ():
            text = item.stringForType_(file_type)
            if text:
                url = foundation.NSURL.URLWithString_(text)
                if url and url.isFileURL() and url.host() in (None, "", "localhost") and url.path():
                    yield str(url.path())
    return paths(files())


@lru_cache(maxsize=1)
def cocoa_view_type():
    import AppKit as NS
    import Foundation as F
    import WebKit as WK
    import objc

    def location(view, info):
        point = view.convertPoint_fromView_(info.draggingLocation(), None)
        area = view.bounds()
        y = point.y - area.origin.y
        return (point.x - area.origin.x, y if view.isFlipped() else area.size.height - y,
                view.window().backingScaleFactor())

    def files(info):
        return cocoa_paths(info, F, NS.NSPasteboardTypeFileURL)

    class SerpensFileDropView(WK.WKWebView, protocols=[objc.protocolNamed("NSDraggingDestination")]):
        def draggingEntered_(self, sender):
            state = self.serpens_drop
            if (sender.draggingSourceOperationMask() & NS.NSDragOperationCopy
                    and state.begin(*location(self, sender))):
                state.loaded(files(sender))
                if state.entered:
                    return NS.NSDragOperationCopy
            state.reset()
            return NS.NSDragOperationNone

        def draggingUpdated_(self, sender):
            state = self.serpens_drop
            if state.active and state.entered and sender.draggingSourceOperationMask() & NS.NSDragOperationCopy:
                state.move(*location(self, sender))
                return NS.NSDragOperationCopy
            return NS.NSDragOperationNone

        def draggingExited_(self, sender):
            self.serpens_drop.leave()

        def prepareForDragOperation_(self, sender):
            return self.serpens_drop.active and self.serpens_drop.entered

        def performDragOperation_(self, sender):
            if not sender.draggingSourceOperationMask() & NS.NSDragOperationCopy:
                self.serpens_drop.leave()
                return False
            return self.serpens_drop.drop(files(sender), *location(self, sender))

        def concludeDragOperation_(self, sender):
            self.serpens_drop.reset()

    return SerpensFileDropView


def create_cocoa_view(window, view_type, rect, config):
    allowed = permissions(window)
    if allowed:
        view_type = cocoa_view_type()
    view = view_type.alloc().initWithFrame_configuration_(rect, config)
    if allowed:
        import AppKit as NS
        view.serpens_drop = window.file_drop = FileDrop(window, allowed)
        view.unregisterDraggedTypes()
        view.registerForDraggedTypes_([NS.NSPasteboardTypeFileURL])
    return view
