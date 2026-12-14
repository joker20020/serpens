"""Native child views, with one WebKit instance and IPC session per label."""

from serpens.desktop import pair


class Child:
    def __init__(self, target):
        self.target = target
        self.gtk = target.platform == "linux"
        self.parent = None
        self.fill = True
        self.x = self.y = 0
        self.width, self.height, _ = target.app.config.window_geometry(target.label)

    def detach(self):
        if self.parent:
            if self.gtk:
                self.parent.stack.remove_overlay(self.target.root_box)
            else:
                self.target.view.removeFromSuperview()
            self.parent = None

    def attach(self, parent):
        if parent.is_menu or getattr(parent, "embedded", False):
            raise ValueError("An embedded view requires a top-level parent")
        if self.parent is parent:
            return
        if self.parent:
            self.detach()
        elif self.gtk:
            self.target.widget.set_child(None)
        else:
            self.target.widget.setContentView_(None)
        if self.gtk:
            parent.stack.add_overlay(self.target.root_box)
        else:
            parent.view.addSubview_(self.target.view)
        self.parent = parent
        self.layout()

    def metrics(self):
        if self.gtk:
            return (self.parent.view.get_width(), self.parent.view.get_height(),
                    self.parent.view.get_scale_factor())
        size = self.parent.view.bounds().size
        return size.width, size.height, self.parent.widget.backingScaleFactor()

    def layout(self):
        if self.gtk:
            box = self.target.root_box
            align = self.target.app.Gtk.Align
            box.set_halign(align.FILL if self.fill else align.START)
            box.set_valign(align.FILL if self.fill else align.START)
            box.set_margin_start(self.x)
            box.set_margin_top(self.y)
            box.set_size_request(*((-1, -1) if self.fill else (self.width, self.height)))
        else:
            import AppKit as NS
            parent = self.parent.view
            width, height, _ = self.metrics()
            w, h = (max(1, width - self.x), max(1, height - self.y)) if self.fill else (self.width, self.height)
            y = self.y if parent.isFlipped() else height - h - self.y
            self.target.view.setFrame_(((self.x, y), (w, h)))
            fixed = NS.NSViewMaxYMargin if parent.isFlipped() else NS.NSViewMinYMargin
            self.target.view.setAutoresizingMask_(
                NS.NSViewWidthSizable | NS.NSViewHeightSizable if self.fill else fixed)

    def control(self, action, value):
        view = self.target.view
        width, height, scale = self.metrics()
        if action == "scale-factor":
            return scale
        if action in ("inner-size", "outer-size"):
            if self.gtk:
                w, h = view.get_width(), view.get_height()
            else:
                size = view.bounds().size
                w, h = size.width, size.height
            return {"width": round(w * scale), "height": round(h * scale)}
        if action in ("inner-position", "outer-position"):
            return {"x": round(self.x * scale), "y": round(self.y * scale)}
        if action == "is-focused":
            if self.gtk:
                return view.has_focus() and self.parent.widget.is_active()
            return bool(self.parent.widget.isKeyWindow() and self.parent.widget.firstResponder() == view)
        if action == "is-visible":
            return self.target.root_box.get_visible() if self.gtk else not view.isHidden()
        if action == "set-focus":
            return view.grab_focus() if self.gtk else self.parent.widget.makeFirstResponder_(view)
        if action in ("show", "hide"):
            if self.gtk:
                self.target.root_box.set_visible(action == "show")
            else:
                view.setHidden_(action == "hide")
        elif action == "close":
            if not self.target.intercept_close():
                self.target.close()
        elif action == "set-position":
            x, y = pair(value)
            if self.gtk and min(x, y) < 0:
                raise ValueError("GTK overlay margins must be nonnegative")
            self.x, self.y = round(x / scale), round(y / scale)
            self.layout()
        elif action in ("set-size", "set-outer-size"):
            w, h = pair(value, size=True)
            self.width, self.height = max(1, round(w / scale)), max(1, round(h / scale))
            self.fill = False
            self.layout()
        elif action == "set-auto-resize":
            if self.fill and not value:
                self.width, self.height = max(1, width - self.x), max(1, height - self.y)
            self.fill = value
            self.layout()
        else:
            raise NotImplementedError(action)
        return True


def close_children(parent):
    for child in tuple(parent.app.windows.values()):
        if getattr(child, "parent", None) == parent.label and getattr(child, "embedded", False):
            child.close()
    if getattr(parent, "child_view", None):
        parent.child_view.detach()
