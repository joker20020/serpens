"""Scoped desktop commands. All native objects are resolved on the GUI thread."""

import asyncio
import base64
from concurrent.futures import Future
from importlib.metadata import version
import json
from math import isfinite
import sys

from serpens.ipc.protocol import Command, Topic


PERMISSIONS = frozenset({"serpens:window-manage", "serpens:app-control", "serpens:menu",
                         "serpens:tray", "serpens:menu-listen", "serpens:tray-listen"})
APP_FIELDS = {"framework-version", "bundle-type", "supports-multiple-windows", "default-icon"}
QUERIES = {
    "inner-size", "inner-position", "outer-size", "outer-position", "available-monitors", "current-monitor",
    "cursor-position", "primary-monitor", "scale-factor", "is-focused", "is-minimized", "is-fullscreen",
    "is-resizable", "is-enabled", "is-maximizable", "is-minimizable", "is-closable", "is-always-on-top",
    "theme", "center", "request-attention", "destroy", "zoom", "clear-effects",
}
SWITCHES = {
    "set-always-on-top", "set-always-on-bottom", "set-enabled", "set-resizable", "set-maximizable",
    "set-minimizable", "set-closable", "set-skip-taskbar", "set-focusable", "set-content-protected",
    "set-simple-fullscreen", "set-visible-on-all-workspaces", "set-fullscreen", "set-ignore-cursor-events", "set-cursor-grab", "set-cursor-visible", "set-shadow", "set-auto-resize",
}
SIZES = {"set-size", "set-outer-size", "set-min-size", "set-max-size"}
POSITIONS = {"monitor-from-point", "set-position", "set-cursor-position"}
TEXT = {"set-theme", "start-resize-dragging", "set-cursor-icon", "set-fullscreen-on-monitor",
        "set-title-bar-style", "prevent-close", "set-effects", "set-background-color", "set-icon", "set-overlay-icon"}
EXTRA = QUERIES | SWITCHES | SIZES | POSITIONS | TEXT | {
    "set-zoom", "set-progress-bar", "set-size-constraints", "set-badge-count", "set-badge-label",
}
BASIC = {"is-decorated", "set-decorations", "is-maximized", "maximize", "unmaximize", "toggle-maximize",
         "minimize", "unminimize", "show", "hide", "is-visible", "set-focus", "start-dragging", "close",
         "set-title", "title", "label"}


def info(config, field):
    if field == "default-icon":
        icon = config.windows_icon if sys.platform == "win32" else config.linux_icon
        if icon and icon.stat().st_size < 45000:
            return base64.b64encode(icon.read_bytes()).decode("ascii")
        return ""
    if field == "framework-version":
        return version("serpens-desktop")
    if field == "supports-multiple-windows":
        return True
    manifest = config.root.parent / "manifest.json"
    if config.root.name == "app" and manifest.is_file():
        data = json.loads(manifest.read_text(encoding="utf-8"))
        if data.get("package_id") == config.package_id:
            return data["installation"]["format"]
    return "development"


def bind(app, config):
    async def run(context, channel, args):
        context.check_cancelled()
        if not context.window:
            return None
        try:
            result = await asyncio.wrap_future(context.window._dispatch(channel, args))
            if isinstance(result, Future):
                result = await asyncio.wait_for(asyncio.wrap_future(result), 15)
        except NotImplementedError:
            return {"error": "UNSUPPORTED"}
        except (ValueError, TypeError, KeyError, OverflowError):
            return {"error": "INVALID_ARGUMENT"}
        except OSError:
            return {"error": "NATIVE_ERROR"}
        return result

    async def manage(*, context, operation, instance, value):
        return await run(context, "manage", (operation, instance, value))

    def handler(channel):
        async def control(*, context, action, value):
            return await run(context, channel, (action, value))
        return control

    commands = {"serpens.window.manage": Command(
        "serpens:window-manage", "operation", {"operation": str, "instance": str, "value": dict},
        manage, with_context=True, nullable=True)}
    for channel, permission in (("menu", "menu"), ("tray", "tray"), ("app", "app-control")):
        commands[f"serpens.{channel}.control"] = Command(
            "serpens:" + permission, "action", {"action": str, "value": dict}, handler(channel + "-api"),
            with_context=True, nullable=True)
    topics = {"serpens.menu.selected": Topic("serpens:menu-listen", "id"),
              "serpens.tray.event": Topic("serpens:tray-listen", "id")}
    if commands.keys() & app.commands.keys() or topics.keys() & app.topics.keys():
        raise ValueError("Desktop command or topic already registered")
    app.commands.update(commands)
    app.topics.update(topics)


def pair(value, *, size=False):
    keys = ("width", "height") if size else ("x", "y")
    if (type(value) is not dict or set(value) != set(keys)
            or any(type(n) is not int or not (-1_000_000 <= n <= 1_000_000) for n in value.values())
            or size and not all(1 <= n <= 32767 for n in value.values())):
        raise ValueError("Expected physical coordinates or dimensions")
    return tuple(value[k] for k in keys)


def validate(action, value):
    if action in SWITCHES or action == "set-decorations":
        return type(value) is bool
    if action in SIZES:
        if action in ("set-min-size", "set-max-size") and value is None:
            return True
        pair(value, size=True)
        return True
    if action in POSITIONS:
        pair(value)
        return True
    if action in TEXT or action == "set-title":
        return isinstance(value, str) and "\0" not in value and len(value) <= 4096
    if action == "set-badge-count":
        return value is None or type(value) is int and 0 <= value <= 2**31 - 1
    if action == "set-badge-label":
        return value is None or isinstance(value, str) and len(value) < 32 and "\0" not in value
    if action == "set-zoom":
        return type(value) in (float, int) and isfinite(value) and 0.25 <= value <= 5
    if action == "set-progress-bar":
        return (isinstance(value, dict) and set(value) == {"state", "progress"}
                and value["state"] in ("none", "normal", "paused", "error", "indeterminate")
                and type(value["progress"]) is int and 0 <= value["progress"] <= 100)
    if action == "set-size-constraints":
        if not isinstance(value, dict) or set(value) != {"min", "max"}:
            return False
        for size in value.values():
            if size is not None:
                pair(size, size=True)
        return True
    return value is None and (action in QUERIES or action in BASIC)


def dispatch(window, action, value):
    if action == "manage":
        return manage(window, *value)
    if action == "app-api":
        return application(window, *value)
    if action in {"menu-api", "tray-api"}:
        if hasattr(window, "desktop"):
            return window.desktop.menus.control(action, *value)
        from .host.webkit_menu import ensure
        menus = ensure(window)
        return (menus.menu if action == "menu-api" else menus.tray)(*value)
    if action not in EXTRA:
        return window.control(action, value)
    if not validate(action, value):
        raise ValueError(action)
    if hasattr(window, "desktop"):
        return window.desktop.control(action, value)
    from .host.webkit_controls import control
    return control(window, action, value)


def describe(window):
    return {"label": window.label, "instance": window.identity, "ready": window.ready,
            "parent": getattr(window, "parent", None), "embedded": getattr(window, "embedded", False)}


def manage(caller, operation, instance, value):
    app = caller.app
    action, _, label = operation.partition(":")
    if not label:
        if operation == "list":
            return [describe(item) for item in app.windows.values() if not item.closed]
        if operation == "focused":
            return next((describe(item) for item in app.windows.values()
                         if not item.closed and dispatch(item, "is-focused", None)), None)
        if operation == "current":
            return describe(caller)
        if operation in EXTRA:
            return dispatch(caller, operation, value.get("data")) if operation in QUERIES else (
                dispatch(caller, operation, value.get("data")) or True)
        raise ValueError(operation)
    if label not in app.config.windows or label == app.config.tray.menu_window:
        raise ValueError(label)
    target = app.windows.get(label)
    if action == "get":
        return describe(target) if target and not target.closed else None
    if action in {"create", "child", "webview"}:
        if label not in app.config.deferred_windows or target is not None or instance:
            raise ValueError(label)
        target = type(caller)(app, label)
        app.windows[label] = target
        try:
            if action != "create":
                attach(target, caller, action == "webview")
            app.notify_plugins("window_created", label)
            target.start()
        except BaseException:
            target.close()
            app.windows.pop(label, None)
            raise
        return describe(target)
    if target is None or target.closed or target.identity != instance:
        return {"error": "STALE_WINDOW"}
    if action == "reparent":
        attach(target, caller, getattr(target, "embedded", False))
        return True
    if action == "label":
        return label
    data = value.get("data")
    if not validate(action, data):
        raise ValueError(action)
    result = dispatch(target, action, data)
    return True if result is None else result


def attach(target, parent, embedded):
    if target.label not in target.app.config.deferred_windows:
        raise ValueError("Only dynamic windows can be reparented")
    current = parent
    while current:
        if current is target:
            raise ValueError("Window ownership cycle")
        current = current.app.windows.get(getattr(current, "parent", None))
    if hasattr(target, "desktop"):
        target.desktop.attach(parent, embedded)
    elif embedded:
        from serpens.host.webkit_children import Child
        if not hasattr(target, "child_view"):
            target.child_view = Child(target)
        target.child_view.attach(parent)
    elif target.platform == "linux":
        target.widget.set_transient_for(parent.widget)
        target.widget.set_destroy_with_parent(True)
    elif target.platform == "macos":
        old = target.widget.parentWindow()
        if old:
            old.removeChildWindow_(target.widget)
        parent.widget.addChildWindow_ordered_(target.widget, 1)
    target.parent = parent.label
    target.embedded = embedded


def application(window, action, value):
    if action in {"profiles", "clear-profile"}:
        if hasattr(window, "desktop"):
            return window.desktop.profile(action, value)
        from serpens.host.webkit_storage import profile
        return profile(window, action, value)
    if action == "exit":
        window.app.handle.quit()
    elif action in {"show", "hide"}:
        for item in tuple(window.app.windows.values()):
            if not item.is_menu and not item.closed:
                item.control(action, None)
    elif action == "set-theme":
        for item in tuple(window.app.windows.values()):
            dispatch(item, action, value["theme"])
    elif action == "set-dock-visibility" and sys.platform == "darwin" and type(value["visible"]) is bool:
        return bool(window.app.native.setActivationPolicy_(0 if value["visible"] else 1))
    else:
        raise NotImplementedError
    return True
