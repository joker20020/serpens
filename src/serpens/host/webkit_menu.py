"""Per-document menus and tray icons for the two WebKit hosts."""

from concurrent.futures import Future
from pathlib import Path
import re

from serpens.desktop import pair


def string(text, limit=128):
    if not isinstance(text, str) or not 0 < len(text) <= limit or any(ord(c) < 32 for c in text):
        raise ValueError("Invalid menu or tray text")
    return text


def icon_file(window, name):
    root = window.app.config.root / "icons"
    path = (root / string(name)).resolve()
    if (Path(name).is_absolute() or ".." in Path(name).parts or not path.is_relative_to(root)
            or path.suffix.lower() != ".png" or not path.is_file()):
        raise ValueError("Expected a PNG under icons/")
    return path


def entries(window, items):
    ids, shortcuts = set(), set()

    def visit(group, depth, active):
        if not isinstance(group, list) or depth > 6:
            raise ValueError("Invalid menu nesting")
        result = []
        for item in group:
            if not isinstance(item, dict) or item.keys() - {
                    "id", "text", "enabled", "checked", "items", "separator", "accelerator", "icon", "nativeIcon"}:
                raise ValueError("Invalid menu item")
            key = string(item["id"])
            if key in ids or len(ids) == 256:
                raise ValueError("Duplicate or excessive menu items")
            ids.add(key)
            for field in {"enabled", "checked", "separator"} & item.keys():
                if type(item[field]) is not bool:
                    raise ValueError(field)
            entry = dict(item, enabled=active and item.get("enabled", True))
            if not item.get("separator"):
                string(item["text"])
                if "nativeIcon" in item:
                    if window.platform != "macos":
                        raise NotImplementedError
                    string(item["nativeIcon"])
                if "icon" in item:
                    entry["image"] = icon_file(window, item["icon"])
                if "items" in item:
                    entry["items"] = visit(item["items"], depth + 1, entry["enabled"])
                elif "accelerator" in item:
                    *mods, code = string(item["accelerator"]).upper().split("+")
                    shortcut = tuple(sorted(mods)), code
                    if (len(set(mods)) != len(mods) or set(mods) - {"CTRL", "ALT", "SHIFT"}
                            or shortcut in shortcuts or not (mods and re.fullmatch("[A-Z0-9]", code)
                            or re.fullmatch("F([1-9]|1[0-9]|2[0-4])", code))):
                        raise ValueError("Duplicate or invalid accelerator")
                    shortcuts.add(shortcut)
                    entry["shortcut"] = shortcut
            result.append(entry)
        return result
    return visit(items, 0, True)


class Menus:
    def __init__(self, window):
        self.window = window
        self.bar = self.popup = None
        self.icons = {}
        self.pending = {}

    def emit(self, name, event):
        if self.window.ready:
            self.window.session.deliver(name, event)

    def select(self, item):
        if item["enabled"]:
            if "checked" in item:
                item["checked"] = not item["checked"]
            self.emit("serpens.menu.selected", {"id": item["id"], "checked": item.get("checked")})

    def click(self, opts, kind, x, y):
        self.emit("serpens.tray.event", {"id": opts["id"], "kind": kind, "x": x, "y": y})

    def targets(self):
        return [ensure(item) for item in tuple(self.window.app.windows.values())
                if not item.closed and not item.is_menu]

    @property
    def adapter(self):
        if self.window.platform == "linux":
            from . import gtk_menu
            return gtk_menu
        from . import cocoa_menu
        return cocoa_menu

    def install(self, targets, items):
        replacements = [(target, self.adapter.Menu(self, target.window, items)) for target in targets]
        for target, bar in replacements:
            target.detach()
            target.bar = bar
            bar.install()

    def detach(self):
        if self.bar:
            self.bar.close()
            self.bar = None

    def remove_app(self):
        app = self.window.app
        if getattr(app, "application_menu", (None,))[0] is self:
            del app.application_menu
            for target in self.targets():
                if target.bar and target.bar.owner is self:
                    target.detach()

    def close(self):
        self.remove_app()
        if self.window.closed or self.bar and self.bar.owner is self:
            self.detach()
        if self.popup:
            self.popup.close()
            self.popup = None
        for icon in self.icons.values():
            icon.close()
        self.icons.clear()
        for icon, future in tuple(self.pending.values()):
            icon.close()
            future.cancel()
        self.pending.clear()

    def menu(self, action, value):
        if action == "popup":
            point = pair(value["position"]) if value.get("position") else None
            if self.popup:
                self.popup.close()
            self.popup = self.adapter.Menu(self, self.window, entries(self.window, value["items"]))
            self.popup.popup(point)
        elif self.window.is_menu:
            raise ValueError("A tray panel cannot own a menu bar")
        elif action in {"windows-menu", "help-menu"}:
            if self.window.platform != "macos":
                raise NotImplementedError
            targets = [target.bar for target in self.targets() if target.bar and target.bar.owner is self]
            if not targets:
                raise ValueError("Install the menu first")
            for bar in targets:
                bar.apply(action.split("-")[0], string(value["id"]))
        elif action == "install-app":
            items = entries(self.window, value["items"])
            self.install(self.targets(), items)
            self.window.app.application_menu = self, items
        elif action == "remove-app":
            self.remove_app()
        elif action == "install":
            self.install([self], entries(self.window, value["items"]))
        elif action == "remove":
            self.detach()
        else:
            raise ValueError(action)
        return True

    def tray(self, action, value):
        key = string(value["id"])
        previous = self.icons.get(key)
        if key in self.pending:
            raise ValueError("Tray icon registration is still pending")
        if action == "get":
            return previous.options if previous else None
        if action == "remove":
            if previous:
                previous.close()
                del self.icons[key]
            return previous is not None
        if action == "popup" and previous:
            return previous.popup()
        if action not in {"create", "update"} or bool(previous) != (action == "update"):
            raise ValueError(action)
        if not previous and len(self.icons) + len(self.pending) >= 16:
            raise ValueError("Tray icon limit exceeded")
        options = dict(id=key, tooltip=key, icon=None, visible=True, left=False, right=True,
                       items=[], title="", template=False, tempDir=None, nativeIcon=None)
        if value.keys() - options.keys():
            raise ValueError("Invalid tray properties")
        if previous:
            options.update(previous.options)
        options.update(value)
        if "icon" in value and "nativeIcon" not in value:
            options.update(nativeIcon=None, template=value.get("template", False))
        string(options["tooltip"], 127)
        if options["title"] != "":
            string(options["title"])
        if any(type(options[k]) is not bool for k in ("left", "right", "visible", "template")):
            raise ValueError("Invalid tray flags")
        if self.window.platform == "linux" and (options["template"] or options["nativeIcon"]):
            raise NotImplementedError("Template and native icons require AppKit")
        if options["tempDir"] is not None:
            if self.window.platform != "linux":
                raise NotImplementedError("Temporary icon directory requires Linux")
            string(options["tempDir"], 4096)
        if options["nativeIcon"] is not None:
            string(options["nativeIcon"])
        icon = icon_file(self.window, options["icon"]) if options["icon"] else self.window.app.config.linux_icon
        entry = self.adapter.Tray(self, options, icon, entries(self.window, options["items"]))
        future = Future()
        self.pending[key] = entry, future

        def complete(success):
            if key not in self.pending or self.pending[key][0] is not entry:
                if not success and self.icons.get(key) is entry:
                    entry.options["visible"] = False
                return
            del self.pending[key]
            if not success or future.done():
                entry.close()
                if not future.done():
                    future.set_result({"error": "NATIVE_ERROR"})
                return
            if previous:
                previous.close()
            self.icons[key] = entry
            future.set_result(True)

        try:
            entry.open(complete) if options["visible"] else complete(True)
        except BaseException:
            complete(False)
            raise
        return future


def ensure(window):
    if not hasattr(window, "menus"):
        window.menus = Menus(window)
    return window.menus


def inherit(window):
    parent = getattr(window.app, "application_menu", None)
    if parent and not window.is_menu and not ensure(window).bar:
        owner, items = parent
        owner.install([ensure(window)], items)
