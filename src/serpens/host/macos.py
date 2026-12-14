"""AppKit and WKWebView development host. All native operations run on the UI thread."""

from collections import deque
import json
from pathlib import Path
import secrets

import AppKit as NS
import Foundation as F
import objc
import WebKit as WK

from serpens.app import run_tray_action, show_tray_window, tray_menu
from serpens.runtime import Runtime

from .webkit import HOST_WORLD, SCHEME, WebKitHost, WebKitSession, webkit_resource


def engine_info():
    bundle = F.NSBundle.bundleForClass_(WK.WKWebView)
    return str(bundle.objectForInfoDictionaryKey_("CFBundleVersion")), "macos"


class SerpensOpenDelegate(F.NSObject, protocols=[objc.protocolNamed("NSApplicationDelegate")]):
    def application_openURLs_(self, application, urls):
        from serpens.distribution.activation import desktop_events

        try:
            events = desktop_events(self.config, [str(url.absoluteString()) for url in urls])
        except (ValueError, OSError):
            return
        self.inbox.enqueue(events)


class MacApp(WebKitHost):
    def __exit__(self, *args):
        if getattr(self, "open_delegate", None):
            self.native.setDelegate_(self.old_delegate)
            self.open_delegate = None
        return super().__exit__(*args)

    def __enter__(self):
        self.engine_version, self.actual_desktop = engine_info()
        self.native = NS.NSApplication.sharedApplication()
        self.native.setActivationPolicy_(NS.NSApplicationActivationPolicyRegular)
        from serpens.distribution.activation import current
        if current.get() is not None:
            self.old_delegate = self.native.delegate()
            self.open_delegate = SerpensOpenDelegate.alloc().init()
            self.open_delegate.config = self.config
            self.open_delegate.inbox = current.get()
            self.native.setDelegate_(self.open_delegate)
        self.native.finishLaunching()
        if self.mode == "isolation" and not all(
            (self.config.isolation_dir / name).is_file() for name in ("index.html", "frame.js")
        ):
            raise FileNotFoundError("Isolation assets are missing")
        self.bridge = Path(__file__).with_name("linux_bridge.js").read_text(encoding="utf-8")
        try:
            self.runtime = Runtime(settings=self.config.runtime)
            for label in self.config.windows:
                if label in getattr(self.config, "deferred_windows", ()):
                    continue
                self.windows[label] = Window(self, label)
                self.notify_plugins("window_created", label)
            for window in self.windows.values():
                window.start()
            self.wait(lambda: all(window.ready for window in self.windows.values()), "document handshake",
                      timeout=self.config.startup_timeout_ms / 1000)
            return self
        except BaseException:
            self.__exit__()
            raise

    def pump(self):
        with objc.autorelease_pool():
            for _ in range(self.config.runtime.ui_batch_size):
                event = self.native.nextEventMatchingMask_untilDate_inMode_dequeue_(
                    NS.NSEventMaskAny, F.NSDate.distantPast(), F.NSDefaultRunLoopMode, True)
                if event is None:
                    break
                self.native.sendEvent_(event)
            self.native.updateWindows()


class _Reply:
    def __init__(self, block):
        self.block = block

    def finish(self, result=None, error=None):
        if self.block is not None:
            callback, self.block = self.block, None
            callback(result, error)

    def return_error_message(self, message):
        self.finish(None, message)


_WKView = WK.WKWebView


def _block_copy(*types):
    # WebKit may pass a block without runtime signature information. Bind
    # Block_copy with the protocol's exact return metadata, locally rather
    # than changing the global metadata of NSObject. PyObjC owns the copy.
    signature = {"retval": {"type": b"v"}, "arguments": {
        index: {"type": encoding} for index, encoding in enumerate((b"^v", *types))
    }}
    functions = {}
    metadata = {"retval": {"already_retained": True, "callable": signature}}
    objc.loadBundleFunctions(None, functions, [("_Block_copy", b"@?@", "", metadata)], False)
    return functions["_Block_copy"]


_copy_decision = _block_copy(b"q")
_copy_reply = _block_copy(b"@", b"@")


class SerpensDelegate(F.NSObject, protocols=[
    objc.protocolNamed("WKNavigationDelegate"), objc.protocolNamed("WKScriptMessageHandlerWithReply"),
    objc.protocolNamed("WKURLSchemeHandler"), objc.protocolNamed("NSWindowDelegate"),
]):
    def webView_startURLSchemeTask_(self, view, task):
        url = task.request().URL()
        window = self.owner
        try:
            data, mime, status, headers = webkit_resource(window.app, str(url.absoluteString()), view)
            headers["Content-Type"] = mime
            response = F.NSHTTPURLResponse.alloc().initWithURL_statusCode_HTTPVersion_headerFields_(
                url, status, "HTTP/1.1", headers)
            task.didReceiveResponse_(response)
            task.didReceiveData_(F.NSData.dataWithBytes_length_(data, len(data)))
            task.didFinish()
        except Exception as error:
            window.app.error = error

    def webView_stopURLSchemeTask_(self, view, task):
        pass  # Files are returned synchronously, so there is no outstanding I/O.

    @objc.typedSelector(b"v@:@@@?")
    def webView_decidePolicyForNavigationAction_decisionHandler_(self, view, navigation, decide):
        window = self.owner
        frame = navigation.targetFrame()
        url = str(navigation.request().URL().absoluteString())
        allowed = False
        if frame is not None and frame.isMainFrame():
            allowed = url == window.origins.app_url and window.app.notify_plugins("on_navigation", window.label, url)
            if allowed:
                window.revoke_session()
        elif frame is not None:
            allowed = url == window.frame_uri and not window.frame_served
        _copy_decision(decide)(WK.WKNavigationActionPolicyAllow if allowed else WK.WKNavigationActionPolicyCancel)

    def webView_didFinishNavigation_(self, view, navigation):
        window = self.owner
        if window.session is None and str(view.URL().absoluteString()) == window.origins.app_url:
            window.begin_session()

    def webViewWebContentProcessDidTerminate_(self, view):
        self.owner.revoke_session()
        self.owner.app.error = RuntimeError("WKWebView renderer terminated")

    @objc.typedSelector(b"v@:@@@?")
    def userContentController_didReceiveScriptMessage_replyHandler_(self, controller, message, callback):
        window = self.owner
        reply = _Reply(_copy_reply(callback))
        frame = message.frameInfo()
        raw = message.body()
        url = str(frame.request().URL().absoluteString())
        try:
            if window.session is None or message.webView() != window.view or not isinstance(raw, str):
                return reply.return_error_message("Inactive document")
            if frame.isMainFrame():
                if url != window.origins.app_url:
                    return reply.return_error_message("Invalid application document")
            elif url != window.frame_uri or json.loads(raw)[0] != "frame_claim":
                return reply.return_error_message("Invalid isolation frame")
            if not window.receive_packet(str(raw), None, reply):
                return reply.return_error_message("Invalid IPC packet")
            if not any(slot and slot[-1] is reply for slot in (window.frame_claim, window.pending_receive)):
                reply.finish()
        except Exception as error:
            reply.return_error_message("WebKit message failed")
            window.app.error = error

    def windowShouldClose_(self, sender):
        return not self.owner.intercept_close()

    def windowWillClose_(self, notification):
        self.owner.close(native=True)

    def windowDidMiniaturize_(self, notification):
        window = self.owner
        if window.tray_enabled:
            window.minimize_to_tray()

    def windowDidResignKey_(self, notification):
        if self.owner.is_menu:
            self.owner.widget.orderOut_(None)

    def trayClicked_(self, sender):
        if not show_tray_window(self.owner.app):
            self.owner.restore_from_tray()

    def traySelected_(self, item):
        self.owner.menu[item.tag()][1]()


class SerpensWindow(NS.NSWindow):
    def canBecomeKeyWindow(self):
        return True


class Window(WebKitSession):
    platform = "macos"

    def __init__(self, app, label):
        self.app, self.label, self.origins = app, label, app.origins
        self.identity = secrets.token_hex(16)
        self.session = self.pending_receive = self.frame_claim = None
        self.outbox = deque()
        self.revoke_session()
        self.closed = False
        self.tray = None
        self.tray_enabled = app.config.minimize_to_tray and label == app.config.windows[0]
        self.delegate = SerpensDelegate.alloc().init()
        self.delegate.owner = self
        self.world = WK.WKContentWorld.worldWithName_(HOST_WORLD)
        config = WK.WKWebViewConfiguration.alloc().init()
        config.setWebsiteDataStore_(WK.WKWebsiteDataStore.nonPersistentDataStore())
        config.setURLSchemeHandler_forURLScheme_(self.delegate, SCHEME)
        self.manager = config.userContentController()
        self.manager.addScriptMessageHandlerWithReply_contentWorld_name_(self.delegate, self.world, "serpens")
        for private, world in ((False, WK.WKContentWorld.pageWorld()), (True, self.world)):
            args = json.dumps(dict(appUrl=self.origins.app_url, appOrigin=self.origins.app,
                                   frameUrl=self.origins.frame_url, frameOrigin=self.origins.isolation,
                                   hostWorld=private))
            script = WK.WKUserScript.alloc().initWithSource_injectionTime_forMainFrameOnly_inContentWorld_(
                f"{app.bridge}({args});", WK.WKUserScriptInjectionTimeAtDocumentStart, False, world)
            self.manager.addUserScript_(script)
        self.is_menu = label == app.config.tray.menu_window
        width, height, decorations = app.config.window_geometry(label)
        rect = F.NSMakeRect(0, 0, width, height)
        self.widget = SerpensWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            rect, self.style(decorations), NS.NSBackingStoreBuffered, False)
        self.widget.setReleasedWhenClosed_(False)
        self.widget.setDelegate_(self.delegate)
        self.widget.setTitle_(app.config.window_title(label))
        self.widget.center()
        from .webkit_drop import create_cocoa_view
        self.view = create_cocoa_view(self, _WKView, rect, config)
        if getattr(app, "devtools", False) and hasattr(self.view, "setInspectable_"):
            self.view.setInspectable_(True)
        self.view.setNavigationDelegate_(self.delegate)
        self.widget.setContentView_(self.view)

    @staticmethod
    def style(enabled):
        return (NS.NSWindowStyleMaskTitled | NS.NSWindowStyleMaskClosable |
                NS.NSWindowStyleMaskMiniaturizable | NS.NSWindowStyleMaskResizable
                if enabled else NS.NSWindowStyleMaskBorderless)

    @property
    def ready(self):
        return self.session is not None and self.session.ready

    def start(self):
        if self.app.visible and not self.is_menu and not getattr(self, "embedded", False):
            self.widget.makeKeyAndOrderFront_(None)
        url = F.NSURL.URLWithString_(self.origins.app_url)
        self.view.loadRequest_(F.NSURLRequest.requestWithURL_(url))

    def minimize_to_tray(self):
        if self.tray is not None:
            return
        self.tray = NS.NSStatusBar.systemStatusBar().statusItemWithLength_(NS.NSVariableStatusItemLength)
        self.tray.button().setTitle_(self.widget.title())
        self.menu = tray_menu(self)
        menu = NS.NSMenu.alloc().init()
        for index, (label, _) in enumerate(self.menu):
            item = menu.addItemWithTitle_action_keyEquivalent_(label, "traySelected:", "")
            item.setTarget_(self.delegate)
            item.setTag_(index)
        if self.app.config.tray.menu_window:
            button = self.tray.button()
            button.setTarget_(self.delegate)
            button.setAction_("trayClicked:")
            button.sendActionOn_(NS.NSEventMaskLeftMouseUp | NS.NSEventMaskRightMouseUp)
        else:
            self.tray.setMenu_(menu)
        self.widget.orderOut_(None)

    def present_menu(self, x, y):
        pointer = NS.NSEvent.mouseLocation()
        bounds = self.widget.frame()
        for screen in NS.NSScreen.screens():
            if F.NSPointInRect(pointer, screen.frame()):
                work = screen.visibleFrame()
                left = max(work.origin.x, min(pointer.x, F.NSMaxX(work) - bounds.size.width))
                top = max(work.origin.y + bounds.size.height, min(pointer.y, F.NSMaxY(work)))
                self.widget.setFrameTopLeftPoint_((left, top))
                break
        self.widget.setLevel_(NS.NSPopUpMenuWindowLevel)
        self.app.native.activateIgnoringOtherApps_(True)
        self.widget.makeKeyAndOrderFront_(None)
        return True

    def activate(self):
        self.app.native.activateIgnoringOtherApps_(True)
        self.restore_from_tray()

    def restore_from_tray(self):
        self.remove_tray()
        if self.widget.isMiniaturized():
            self.widget.deminiaturize_(None)
        self.widget.makeKeyAndOrderFront_(None)

    def remove_tray(self):
        if self.tray is not None:
            NS.NSStatusBar.systemStatusBar().removeStatusItem_(self.tray)
            self.tray = None

    def control(self, action, value):
        if getattr(self, "embedded", False):
            return self.child_view.control(action, value)
        widget = self.widget
        if action == "tray":
            return run_tray_action(self, value)
        if action == "set-title":
            return widget.setTitle_(value)
        if action == "set-decorations":
            title = widget.title()
            widget.setStyleMask_(self.style(value))
            widget.setTitle_(title)
            return
        if action == "is-decorated":
            return bool(widget.styleMask() & NS.NSWindowStyleMaskTitled)
        if action in {"maximize", "unmaximize", "toggle-maximize"}:
            if action == "toggle-maximize" or widget.isZoomed() != (action == "maximize"):
                widget.zoom_(None)
            return
        if action == "minimize":
            return self.minimize_to_tray() if self.tray_enabled else widget.miniaturize_(None)
        if action == "start-dragging":
            event = self.app.native.currentEvent()
            if event and event.type() == NS.NSEventTypeLeftMouseDown:
                widget.performWindowDragWithEvent_(event)
            return
        return {"show": self.restore_from_tray, "unminimize": self.restore_from_tray,
                "set-focus": self.restore_from_tray, "title": lambda: str(widget.title()),
                "hide": lambda: widget.orderOut_(None), "is-visible": widget.isVisible,
                "is-maximized": widget.isZoomed, "close": lambda: None if self.intercept_close() else self.close()}[action]()

    def reply(self, context, reply, payload):
        reply.finish(json.dumps(payload, ensure_ascii=True))

    def execute(self, script, done, *, world=None, session=None):
        def complete(value, error):
            if self.closed or session is not None and session is not self.session:
                return
            if error is not None:
                self.app.error = RuntimeError(str(error))
            else:
                done(bool(value) if world else value)

        target = self.world if world else WK.WKContentWorld.pageWorld()
        self.view.evaluateJavaScript_inFrame_inContentWorld_completionHandler_(script, None, target, complete)

    def run(self, expression):
        result = []
        def complete(value, error):
            if error is not None:
                self.app.error = RuntimeError(str(error))
            else:
                result.append(json.loads(value))
        self.view.callAsyncJavaScript_arguments_inFrame_inContentWorld_completionHandler_(
            f"return JSON.stringify(({expression}));", {}, None, WK.WKContentWorld.pageWorld(), complete)
        self.app.wait(lambda: bool(result), "JavaScript result")
        return result[0]

    def close(self, native=False):
        if self.closed:
            return
        self.closed = True
        from .webkit_children import close_children
        close_children(self)
        self.remove_tray()
        self.revoke_session()
        self.manager.removeScriptMessageHandlerForName_contentWorld_("serpens", self.world)
        self.view.stopLoading()
        self.view.setNavigationDelegate_(None)
        self.widget.setDelegate_(None)
        if not native:
            self.widget.close()
        self.app.windows.pop(self.label, None)
        self.app.notify_plugins("window_closed", self.label)
        self.delegate.owner = None
