"""GTK4 menu bars, popovers and persistent Linux StatusNotifierItems."""

from pathlib import Path
import secrets
import tempfile

from .linux_tray import StatusNotifierItem
from serpens.paths import AppPaths


class Menu:
    def __init__(self, owner, window, entries):
        self.owner, self.window = owner, window
        self.prefix = "serpens" + secrets.token_hex(8)
        self.group = window.app.Gio.SimpleActionGroup.new()
        self.keys = window.app.Gtk.ShortcutController.new()
        self.keys.set_scope(window.app.Gtk.ShortcutScope.MANAGED)
        self.model = self.build(entries)
        self.wrapped = any("items" not in item for item in entries)
        self.bar = self.popover = None

    def build(self, entries):
        app = self.window.app
        model = app.Gio.Menu.new()
        grouped = any(entry.get("separator") for entry in entries)
        section = app.Gio.Menu.new() if grouped else model
        for entry in entries:
            if entry.get("separator"):
                if section.get_n_items():
                    model.append_section(None, section)
                section = app.Gio.Menu.new()
                continue
            label = entry["text"].replace("_", "__")
            name = "item" + secrets.token_hex(8)
            action_name = self.prefix + "." + name
            if "items" in entry:
                item = app.Gio.MenuItem.new_submenu(label, self.build(entry["items"]))
                item.set_attribute_value("submenu-action", app.GLib.Variant("s", action_name))
            else:
                item = app.Gio.MenuItem.new(label, action_name)
            if "items" in entry:
                action = app.Gio.SimpleAction.new_stateful(name, None, app.GLib.Variant("b", False))
            elif "checked" in entry:
                action = app.Gio.SimpleAction.new_stateful(name, None, app.GLib.Variant("b", entry["checked"]))
            else:
                action = app.Gio.SimpleAction.new(name, None)
            action.set_enabled(entry["enabled"])
            if "items" not in entry:
                action.connect("activate", self.selected, entry)
            self.group.add_action(action)
            if "image" in entry:
                item.set_icon(app.Gio.FileIcon.new(app.Gio.File.new_for_path(str(entry["image"]))))
            if "shortcut" in entry:
                mods, key = entry["shortcut"]
                combo = "".join("<" + mod.lower() + ">" for mod in mods) + (key.lower() if len(key) == 1 else key)
                trigger = app.Gtk.ShortcutTrigger.parse_string(combo)
                if not trigger:
                    raise ValueError("Invalid GTK accelerator")
                shortcut = app.Gtk.Shortcut.new(trigger, app.Gtk.NamedAction.new(action_name))
                self.keys.add_shortcut(shortcut)
                item.set_attribute_value("accel", app.GLib.Variant("s", combo))
            section.append_item(item)
        if grouped and section.get_n_items():
            model.append_section(None, section)
        return model

    def selected(self, action, _, entry):
        self.owner.select(entry)
        if "checked" in entry:
            action.set_state(self.window.app.GLib.Variant("b", entry["checked"]))

    def install(self):
        app = self.window.app
        model = self.model
        if self.wrapped:
            model = app.Gio.Menu.new()
            model.append_submenu(self.window.widget.get_title(), self.model)
        self.bar = app.Gtk.PopoverMenuBar.new_from_model(model)
        self.window.widget.insert_action_group(self.prefix, self.group)
        self.window.widget.add_controller(self.keys)
        self.window.root_box.prepend(self.bar)

    def popup(self, position=None):
        app = self.window.app
        self.popover = app.Gtk.PopoverMenu.new_from_model(self.model)
        self.popover.insert_action_group(self.prefix, self.group)
        self.popover.set_parent(self.window.root_box)
        box = app.Gdk.Rectangle()
        box.width = box.height = 1
        if position:
            scale = self.window.widget.get_scale_factor()
            box.x, box.y = (round(n / scale) for n in position)
        else:
            pointer = self.window.widget.get_display().get_default_seat().get_pointer()
            surface = self.window.widget.get_surface()
            if pointer and surface:
                _, x, y, _ = surface.get_device_position(pointer)
                box.x, box.y = round(x), round(y)
        self.popover.set_pointing_to(box)
        self.popover.popup()

    def close(self):
        if self.popover:
            self.popover.popdown()
            self.popover.unparent()
            self.popover = None
        if self.bar:
            self.window.widget.remove_controller(self.keys)
            self.window.widget.insert_action_group(self.prefix, None)
            self.window.root_box.remove(self.bar)
            self.bar = None


class Tray:
    def __init__(self, owner, options, icon, entries):
        self.owner, self.options, self.entries = owner, options, entries
        self.icon, self.native = icon, None
        self.temp = self.menu = None
        config = self.owner.window.app.config
        if options.get("tempDir"):
            root = AppPaths(config.package_id, config.root).app_cache_dir()
            if Path(options["tempDir"]).resolve() != root.resolve():
                raise ValueError("Custom icon directory must be the application cache")

    def open(self, complete):
        app = self.owner.window.app
        opts, icon = self.options, self.icon
        if opts.get("tempDir") and icon:
            root = Path(opts["tempDir"]).resolve()
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.temp = tempfile.TemporaryDirectory(prefix="serpens-tray-", dir=root)
            file = Path(self.temp.name) / "icon.png"
            file.write_bytes(icon.read_bytes())
            icon = file
        self.native = StatusNotifierItem(
            app.Gio, app.GLib, app.config.package_id + "." + opts["id"], opts["tooltip"], icon,
            hide=lambda: complete(True), unavailable=lambda _: complete(False), restore=None, popup=None,
            menu=[], timeout_ms=app.config.runtime.tray_registration_timeout_ms,
        )
        self.native.on_click = self.clicked
        self.native.children = {}
        self.native.item_properties["Title"] = app.GLib.Variant("s", opts["title"] or opts["tooltip"])
        if self.temp:
            self.native.item_properties["IconName"] = app.GLib.Variant("s", str(icon))
        self.add_items(0, self.entries)
        self.native.start()

    def add_items(self, parent, entries):
        variant = self.native.GLib.Variant
        children = self.native.children[parent] = []
        for entry in entries:
            index = len(self.native.menu_items)
            children.append(index)
            attrs = self.native.menu_items[index] = {}
            if entry.get("separator"):
                attrs["type"] = variant("s", "separator")
                continue
            attrs["label"] = variant("s", entry["text"])
            attrs["enabled"] = variant("b", entry["enabled"])
            if "image" in entry:
                attrs["icon-data"] = variant("ay", entry["image"].read_bytes())
            if "items" in entry:
                attrs["children-display"] = variant("s", "submenu")
                self.add_items(index, entry["items"])
            elif entry["enabled"]:
                if "checked" in entry:
                    attrs["toggle-type"] = variant("s", "checkmark")
                    attrs["toggle-state"] = variant("i", int(entry["checked"]))
                self.native.actions[index] = lambda item=entry, props=attrs: self.select(item, props)

    def select(self, item, attrs):
        self.owner.select(item)
        if "checked" in item:
            attrs["toggle-state"] = self.native.GLib.Variant("i", int(item["checked"]))

    def clicked(self, method, x, y):
        kind = {"Activate": "left", "SecondaryActivate": "middle", "ContextMenu": "right"}[method]
        self.owner.click(self.options, kind, x, y)
        if self.entries and self.options.get(kind) and self.owner.window.widget.get_visible():
            self.popup()

    def popup(self):
        if not self.owner.window.widget.get_visible() or not self.entries:
            raise NotImplementedError("Popover requires a visible window and menu")
        if self.menu:
            self.menu.close()
        self.menu = Menu(self.owner, self.owner.window, self.entries)
        self.menu.popup()
        return True

    def close(self):
        if self.native:
            self.native.close()
            self.native = None
        if self.menu:
            self.menu.close()
            self.menu = None
        if self.temp:
            self.temp.cleanup()
            self.temp = None
