"""GTK and AppKit implementations of physical-pixel desktop controls."""

import time

from serpens.desktop import pair


def _area(x, y, width, height, scale):
    return {"position": {"x": round(x * scale), "y": round(y * scale)},
            "size": {"width": round(width * scale), "height": round(height * scale)}}


def _find(monitors, value):
    x, y = pair(value)
    for monitor in monitors:
        left, top = pair(monitor["position"])
        width, height = pair(monitor["size"], size=True)
        if left <= x < left + width and top <= y < top + height:
            return monitor
    return None


def _gtk_monitor(display, monitor):
    if not monitor:
        return None
    geometry = monitor.get_geometry()
    scale = monitor.get_scale_factor()
    area = _area(geometry.x, geometry.y, geometry.width, geometry.height, scale)
    work = None
    if hasattr(monitor, "get_workarea"):
        region = monitor.get_workarea()
        work = _area(region.x, region.y, region.width, region.height, scale)
    primary = display.get_primary_monitor() if hasattr(display, "get_primary_monitor") else None
    return dict(area, name=monitor.get_connector() or monitor.get_model() or "",
                scaleFactor=scale, workArea=work, primary=monitor == primary if primary else None)


def _launcher_update(app, action, value):
    """Send application-wide hints to Ubuntu Dock and other LauncherEntry consumers."""
    variant = app.GLib.Variant
    if action == "set-badge-count":
        fields = {"count": variant("x", value or 0), "count-visible": variant("b", bool(value))}
    else:
        if value["state"] not in ("none", "normal"):
            raise NotImplementedError(value["state"])
        fields = {"progress": variant("d", value["progress"] / 100),
                  "progress-visible": variant("b", value["state"] == "normal")}
    desktop = f"application://{app.config.package_id}.desktop"
    if app.launcher_bus is None or app.launcher_bus.is_closed():
        app.launcher_bus = app.Gio.bus_get_sync(app.Gio.BusType.SESSION, None)
    app.launcher_bus.emit_signal(None, "/com/canonical/Unity/LauncherEntry", "com.canonical.Unity.LauncherEntry",
                                 "Update", variant("(sa{sv})", (desktop, fields)))


def _gtk(window, action, value):
    widget, view = window.widget, window.view
    display = widget.get_display()
    scale = widget.get_scale_factor()
    surface = widget.get_surface() if action in {
        "current-monitor", "outer-size", "is-minimized", "start-resize-dragging",
        "set-skip-taskbar", "request-attention",
    } else None
    if action == "available-monitors":
        return [_gtk_monitor(display, item) for item in display.get_monitors()]
    if action == "current-monitor" and surface:
        return _gtk_monitor(display, display.get_monitor_at_surface(surface))
    if action == "primary-monitor" and hasattr(display, "get_primary_monitor"):
        return _gtk_monitor(display, display.get_primary_monitor())
    if action == "monitor-from-point":
        return _find(_gtk(window, "available-monitors", None), value)
    if action == "inner-size":
        return {"width": view.get_width() * scale, "height": view.get_height() * scale}
    if action == "outer-size" and surface:
        return {"width": surface.get_width() * scale, "height": surface.get_height() * scale}
    if action == "scale-factor":
        return scale
    if action == "is-focused":
        return bool(widget.is_active())
    if action == "is-minimized" and surface:
        return bool(surface.get_state() & window.app.Gdk.ToplevelState.MINIMIZED)
    if action == "is-enabled":
        return widget.get_sensitive()
    if action == "is-resizable":
        return widget.get_resizable()
    if action == "is-fullscreen":
        return widget.is_fullscreen()
    if action == "is-closable":
        return widget.get_deletable()
    if action == "zoom":
        return view.get_zoom_level()
    if action == "set-zoom":
        view.set_zoom_level(value)
    elif action == "set-enabled":
        widget.set_sensitive(value)
    elif action == "set-resizable":
        widget.set_resizable(value)
    elif action == "set-focusable":
        widget.set_focusable(value)
    elif action == "set-closable":
        widget.set_deletable(value)
    elif action in {"set-progress-bar", "set-badge-count"}:
        _launcher_update(window.app, action, value)
    elif action in {"set-skip-taskbar", "request-attention"} and surface and window.app.actual_desktop == "x11":
        if action == "set-skip-taskbar":
            window.app.x11_surface.set_skip_taskbar_hint(surface, value)
        elif not widget.is_active():
            window.app.x11_surface.set_urgency_hint(surface, True)
            window.urgent = True
    elif action == "set-fullscreen":
        widget.fullscreen() if value else widget.unfullscreen()
    elif action == "set-fullscreen-on-monitor":
        for monitor in display.get_monitors():
            if monitor.get_connector() == value:
                widget.fullscreen_on_monitor(monitor)
                return True
        raise ValueError("Unknown monitor")
    elif action in ("set-size", "set-outer-size", "set-min-size"):
        width, height = pair(value, size=True) if value else (-scale, -scale)
        setter = widget.set_size_request if action == "set-min-size" else widget.set_default_size
        setter(round(width / scale), round(height / scale))
    elif action == "set-background-color":
        color = window.app.Gdk.RGBA()
        if not color.parse(value):
            raise ValueError(value)
        view.set_background_color(color)
    elif action == "set-cursor-icon":
        view.set_cursor_from_name(value)
    elif action == "set-cursor-visible":
        view.set_cursor_from_name("default" if value else "none")
    elif action == "start-resize-dragging" and surface:
        device = display.get_default_seat().get_pointer()
        if device:
            _, x, y, modifiers = surface.get_device_position(device)
            gdk = window.app.Gdk
            edge = value.replace("East", "_East").replace("West", "_West").strip("_").upper()
            if modifiers & gdk.ModifierType.BUTTON1_MASK:
                if edge not in {"NORTH", "SOUTH", "EAST", "WEST", "NORTH_EAST",
                                "NORTH_WEST", "SOUTH_EAST", "SOUTH_WEST"}:
                    raise ValueError(value)
                surface.begin_resize(getattr(gdk.SurfaceEdge, edge), device, 1, x, y, gdk.CURRENT_TIME)
                return True
        raise ValueError("Resize requires an active pointer press")
    else:
        raise NotImplementedError(action)
    return True


def _mac(window, action, value):
    import AppKit as NS

    widget, view = window.widget, window.view
    scale = widget.backingScaleFactor()
    screens = NS.NSScreen.screens()
    top = screens[0].frame().size.height

    def area(rect, ratio):
        return _area(rect.origin.x, top - rect.origin.y - rect.size.height, rect.size.width, rect.size.height, ratio)

    def describe(screen):
        ratio = screen.backingScaleFactor()
        return dict(area(screen.frame(), ratio), name=str(screen.localizedName()), scaleFactor=ratio,
                    workArea=area(screen.visibleFrame(), ratio), primary=screen == screens[0])

    if action == "available-monitors":
        return [describe(screen) for screen in screens]
    if action == "current-monitor":
        return describe(widget.screen() or screens[0])
    if action == "primary-monitor":
        return describe(screens[0])
    if action == "monitor-from-point":
        return _find(_mac(window, "available-monitors", None), value)
    if action == "scale-factor":
        return scale
    if action in {"inner-position", "outer-position", "inner-size", "outer-size"}:
        bounds = widget.frame()
        if action.startswith("inner"):
            bounds = widget.contentRectForFrameRect_(bounds)
        return area(bounds, scale)[action.split("-")[1]]
    if action == "is-fullscreen":
        return bool(widget.styleMask() & NS.NSWindowStyleMaskFullScreen)
    if action == "is-minimized":
        return widget.isMiniaturized()
    if action == "is-focused":
        return widget.isKeyWindow()
    if action == "is-always-on-top":
        return widget.level() == NS.NSFloatingWindowLevel
    if action == "theme":
        return "dark" if "Dark" in widget.effectiveAppearance().name() else "light"
    if action == "zoom":
        return view.pageZoom()
    styles = {"resizable": NS.NSWindowStyleMaskResizable, "closable": NS.NSWindowStyleMaskClosable,
              "minimizable": NS.NSWindowStyleMaskMiniaturizable}
    if action.startswith("is-") and action[3:] in styles:
        return bool(widget.styleMask() & styles[action[3:]])
    if action.startswith("set-") and action[4:] in styles:
        flag = styles[action[4:]]
        widget.setStyleMask_(widget.styleMask() | flag if value else widget.styleMask() & ~flag)
    elif action == "set-position":
        x, y = pair(value)
        widget.setFrameTopLeftPoint_((x / scale, top - y / scale))
    elif action in ("set-size", "set-outer-size", "set-min-size", "set-max-size"):
        width, height = pair(value, size=True) if value else ((0, 0) if action == "set-min-size" else (32767, 32767))
        size = (width / scale, height / scale)
        if action == "set-outer-size":
            widget.setFrame_display_((widget.frame().origin, size), True)
        else:
            {"set-size": widget.setContentSize_, "set-min-size": widget.setMinSize_,
             "set-max-size": widget.setMaxSize_}[action](size)
    elif action == "set-zoom":
        view.setPageZoom_(value)
    elif action == "set-theme":
        name = {"dark": NS.NSAppearanceNameDarkAqua, "light": NS.NSAppearanceNameAqua, "system": None}[value]
        widget.setAppearance_(NS.NSAppearance.appearanceNamed_(name) if name else None)
    elif action == "center":
        widget.center()
    elif action == "request-attention":
        window.app.native.requestUserAttention_(NS.NSInformationalRequest)
    elif action == "set-fullscreen":
        if bool(widget.styleMask() & NS.NSWindowStyleMaskFullScreen) != value:
            widget.toggleFullScreen_(None)
    elif action == "set-always-on-top":
        widget.setLevel_(NS.NSFloatingWindowLevel if value else NS.NSNormalWindowLevel)
    elif action == "set-ignore-cursor-events":
        widget.setIgnoresMouseEvents_(value)
    elif action == "set-shadow":
        widget.setHasShadow_(value)
    elif action == "set-simple-fullscreen":
        saved = getattr(window, "simple_fullscreen", None)
        if value and not saved:
            window.simple_fullscreen = widget.styleMask(), widget.frame()
            widget.setStyleMask_(NS.NSWindowStyleMaskBorderless)
            widget.setFrame_display_((widget.screen() or screens[0]).frame(), True)
        elif not value and saved:
            widget.setStyleMask_(saved[0])
            widget.setFrame_display_(saved[1], True)
            window.simple_fullscreen = None
    elif action == "set-visible-on-all-workspaces":
        flag = NS.NSWindowCollectionBehaviorCanJoinAllSpaces
        old = widget.collectionBehavior()
        widget.setCollectionBehavior_((old | flag) if value else old & ~flag)
    elif action == "set-title-bar-style":
        if value not in {"overlay", "transparent", "visible"}:
            raise ValueError(value)
        flag = NS.NSWindowStyleMaskFullSizeContentView
        mask = widget.styleMask()
        widget.setStyleMask_((mask | flag) if value == "overlay" else mask & ~flag)
        widget.setTitlebarAppearsTransparent_(value != "visible")
        widget.setTitleVisibility_(NS.NSWindowTitleHidden if value == "overlay" else NS.NSWindowTitleVisible)
    elif action in {"set-badge-count", "set-badge-label"}:
        window.app.native.dockTile().setBadgeLabel_(str(value) if value else None)
    elif action == "set-background-color" and hasattr(view, "setUnderPageBackgroundColor_"):
        import re
        if not re.fullmatch("#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?", value):
            raise ValueError(value)
        rgba = bytes.fromhex(value[1:] + ("ff" if len(value) == 7 else ""))
        color = NS.NSColor.colorWithSRGBRed_green_blue_alpha_(*(n / 255 for n in rgba))
        view.setUnderPageBackgroundColor_(color)
        widget.setOpaque_(rgba[-1] == 255)
        widget.setBackgroundColor_(color)
    else:
        raise NotImplementedError(action)
    return True


def control(window, action, value):
    if action == "prevent-close":
        if not window.pending_close or value != window.pending_close[0]:
            raise ValueError("Close request expired")
        window.pending_close = None
        return True
    if action == "destroy":
        window.close()
        return True
    if getattr(window, "embedded", False) and action not in {
            "set-zoom", "zoom", "set-background-color", "theme", "set-cursor-visible", "set-cursor-icon"}:
        return window.child_view.control(action, value)
    return (_gtk if window.platform == "linux" else _mac)(window, action, value)


def tick(window):
    if window.pending_close and time.monotonic() >= window.pending_close[1]:
        window.close()
        return
    if not window.ready or window.closed:
        return
    current = (control(window, "inner-size", None), control(window, "is-focused", None),
               control(window, "scale-factor", None))
    if window.platform == "macos":
        if current[1] and hasattr(window, "menus") and window.menus.bar:
            window.menus.bar.activate()
        current += (control(window, "outer-position", None), control(window, "theme", None))
    previous = getattr(window, "_state", None)
    window._state = current
    if previous is None or current == previous:
        return
    size, focused, scale = current[:3]
    if window.platform == "macos":
        if previous[3] != current[3]:
            window.session.system_event("move", current[3])
        if previous[4] != current[4]:
            window.session.system_event("theme-changed", {"theme": current[4]})
    if previous[0] != size:
        window.session.system_event("resize", size)
    if previous[1] != focused:
        if focused and getattr(window, "urgent", False):
            window.app.x11_surface.set_urgency_hint(window.widget.get_surface(), False)
            window.urgent = False
        window.session.system_event("focus" if focused else "blur", {})
    if previous[2] != scale:
        window.session.system_event("scale-change", {"scaleFactor": scale})
