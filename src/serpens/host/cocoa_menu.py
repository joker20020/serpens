"""AppKit menus and status items. Loaded only on macOS."""

import AppKit as NS
import Foundation as F
import objc


class SerpensMenuAction(F.NSObject):
    @objc.IBAction
    def selected_(self, sender):
        if self.callback:
            self.callback(sender)


def action(callback):
    target = SerpensMenuAction.alloc().init()
    target.callback = callback
    return target


def image(path=None, native=None):
    if native:
        item = NS.NSImage.imageNamed_("NS" + native)
        if item is None and hasattr(NS.NSImage, "imageWithSystemSymbolName_accessibilityDescription_"):
            item = NS.NSImage.imageWithSystemSymbolName_accessibilityDescription_(native, native)
        if item:
            item = item.copy()
    elif path:
        item = NS.NSImage.alloc().initWithContentsOfFile_(str(path))
    else:
        return None
    if item is None:
        raise ValueError("Invalid menu or status icon")
    item.setSize_((18, 18))
    return item


class Menu:
    def __init__(self, owner, window, entries):
        self.owner, self.window = owner, window
        self.targets, self.submenus = [], {}
        self.native = self.build(entries)
        self.roles = {}
        self.prior = {}

    def build(self, entries):
        menu = NS.NSMenu.alloc().initWithTitle_("")
        menu.setAutoenablesItems_(False)
        for entry in entries:
            if entry.get("separator"):
                menu.addItem_(NS.NSMenuItem.separatorItem())
                continue
            mods, key = entry.get("shortcut", ((), ""))
            equivalent = chr(0xf703 + int(key[1:])) if len(key) > 1 else key.lower()
            item = menu.addItemWithTitle_action_keyEquivalent_(entry["text"], None, equivalent)
            item.setEnabled_(entry["enabled"])
            if mods or equivalent:
                mask = {"CTRL": NS.NSEventModifierFlagControl, "ALT": NS.NSEventModifierFlagOption,
                        "SHIFT": NS.NSEventModifierFlagShift}
                item.setKeyEquivalentModifierMask_(sum(mask[mod] for mod in mods))
            if "items" in entry:
                child = self.build(entry["items"])
                child.setTitle_(entry["text"])
                item.setSubmenu_(child)
                self.submenus[entry["id"]] = child
            else:
                target = action(lambda sender, value=entry: self.select(sender, value))
                self.targets.append(target)
                item.setTarget_(target)
                item.setAction_("selected:")
                item.setState_(int(entry.get("checked", False)))
            if "image" in entry or "nativeIcon" in entry:
                item.setImage_(image(entry.get("image"), entry.get("nativeIcon")))
        return menu

    def select(self, sender, entry):
        self.owner.select(entry)
        if "checked" in entry:
            sender.setState_(int(entry["checked"]))

    def install(self):
        if self.window.widget.isKeyWindow():
            self.activate()

    def activate(self):
        app = self.window.app
        old = getattr(app, "active_main_menu", None)
        if old is self:
            return
        if old:
            old.deactivate()
        self.prior["main"] = app.native.mainMenu()
        app.native.setMainMenu_(self.native)
        app.active_main_menu = self
        for role, key in self.roles.items():
            self.apply(role, key)

    def apply(self, role, key):
        app = self.window.app
        if key not in self.submenus:
            raise ValueError("Unknown submenu")
        self.roles[role] = key
        if getattr(app, "active_main_menu", None) is self:
            if role not in self.prior:
                self.prior[role] = getattr(app.native, role + "Menu")()
            getattr(app.native, "set" + role.title() + "Menu_")(self.submenus[key])

    def deactivate(self):
        app = self.window.app
        if getattr(app, "active_main_menu", None) is self:
            for role, menu in reversed(tuple(self.prior.items())):
                getattr(app.native, "set" + role.title() + "Menu_")(menu)
            self.prior.clear()
            app.active_main_menu = None

    def popup(self, position=None):
        point = NS.NSEvent.mouseLocation()
        if position:
            scale = self.window.widget.backingScaleFactor()
            point = (position[0] / scale, NS.NSScreen.screens()[0].frame().size.height - position[1] / scale)
        self.native.popUpMenuPositioningItem_atLocation_inView_(None, point, None)

    def close(self):
        self.deactivate()
        for target in self.targets:
            target.callback = None
        self.targets.clear()


class Tray:
    def __init__(self, owner, options, icon, entries):
        self.owner, self.options = owner, options
        self.menu = Menu(owner, owner.window, entries) if entries else None
        self.icon = image(icon, options.get("nativeIcon"))
        if self.icon:
            self.icon.setTemplate_(options["template"])
        self.native = self.target = None

    def open(self, complete):
        self.native = NS.NSStatusBar.systemStatusBar().statusItemWithLength_(NS.NSVariableStatusItemLength)
        button = self.native.button()
        button.setToolTip_(self.options["tooltip"])
        button.setTitle_(self.options["title"] or ("" if self.icon else self.options["tooltip"]))
        if self.icon:
            button.setImage_(self.icon)
        self.target = action(self.clicked)
        button.setTarget_(self.target)
        button.setAction_("selected:")
        button.sendActionOn_(NS.NSEventMaskLeftMouseUp | NS.NSEventMaskRightMouseUp | NS.NSEventMaskOtherMouseUp)
        complete(True)

    def clicked(self, _sender):
        event = self.owner.window.app.native.currentEvent()
        kind = {0: "left", 1: "right", 2: "middle"}.get(event.buttonNumber(), "middle")
        if event.clickCount() > 1:
            kind = "double-click"
        pt = NS.NSEvent.mouseLocation()
        factor = self.owner.window.widget.backingScaleFactor()
        self.owner.click(self.options, kind, round(pt.x * factor),
                         round((NS.NSScreen.screens()[0].frame().size.height - pt.y) * factor))
        if self.menu and self.options.get(kind):
            self.menu.popup()

    def popup(self):
        if not self.menu:
            raise ValueError("Missing tray menu")
        self.menu.popup()
        return True

    def close(self):
        if self.native:
            NS.NSStatusBar.systemStatusBar().removeStatusItem_(self.native)
            self.native = None
        if self.target:
            self.target.callback = None
        if self.menu:
            self.menu.close()
