"""Expose only the current WebKit website data store, never an arbitrary path."""

from concurrent.futures import Future


def profile(window, action, value):
    # GTK uses a shared app network session. Each WKWebView has its own ephemeral store.
    name = window.label if window.platform == "macos" else "default"
    if action == "profiles":
        return [name]
    if value.get("id", name) != name:
        raise ValueError("Only the current store may be cleared")
    result = Future()

    def finish(ok):
        if not result.done():
            result.set_result(True if ok else {"error": "NATIVE_ERROR"})

    if window.platform == "macos":
        from Foundation import NSDate
        from WebKit import WKWebsiteDataStore

        manager = window.view.configuration().websiteDataStore()
        manager.removeDataOfTypes_modifiedSince_completionHandler_(
            WKWebsiteDataStore.allWebsiteDataTypes(), NSDate.distantPast(), lambda: finish(True))
    elif window.platform == "linux":
        from gi.repository import GLib

        def completed(manager, operation, *_):
            try:
                finish(manager.clear_finish(operation))
            except GLib.Error:
                finish(False)

        manager = window.app.network.get_website_data_manager()
        manager.clear(window.app.WebKit.WebsiteDataTypes.ALL, 0, None, completed, None)
    else:
        raise NotImplementedError
    return result
