"""Real desktop integration tests. No browser driver is required by the default path."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time

from . import __main__ as launcher
from .config import ProjectConfig
from .plugins import prepare_plugins


class InvokeError(RuntimeError):
    """An IPC rejection returned to the document."""


@contextmanager
def _project(config):
    # The CLI prepends the project directory to sys.path. A test process can load
    # several independent projects whose factory is always named app:create_app.
    entry = (config.entry or "").split(":")[0].split(".")[0]
    paths = list(sys.path)
    shadowed = {}
    if (config.root / (entry + ".py")).is_file() or (entry and (config.root / entry).is_dir()):
        for name in tuple(sys.modules):
            if name == entry or name.startswith(entry + "."):
                shadowed[name] = sys.modules.pop(name)
    loaded = set(sys.modules)
    environment = config.environment().resolve()
    try:
        yield launcher.load_app(config)
    finally:
        sys.path[:] = paths
        for name in set(sys.modules) - loaded:
            source = getattr(sys.modules.get(name), "__file__", None)
            if (source and Path(source).is_relative_to(config.root)
                    and not Path(source).is_relative_to(environment)):
                sys.modules.pop(name, None)
        sys.modules.update(shadowed)


@contextmanager
def _profile():
    root = Path(tempfile.mkdtemp(prefix="serpens-test-"))
    try:
        yield root
    finally:
        # WebView2 may still have files open briefly after its last COM release.
        until = time.monotonic() + 8
        while root.exists():
            try:
                shutil.rmtree(root)
            except OSError:
                if time.monotonic() >= until:
                    raise
                time.sleep(0.1)


@contextmanager
def _webview_arguments():
    key = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"
    if key in os.environ or "WEBVIEW2_USER_DATA_FOLDER" in os.environ:
        raise RuntimeError("WebDriver requires an isolated WebView2 environment")
    os.environ[key] = "--remote-debugging-address=127.0.0.1 --remote-debugging-port=0"
    try:
        yield
    finally:
        os.environ.pop(key, None)


def _attach(driver, profile):
    from selenium import webdriver
    from selenium.webdriver.edge.service import Service

    record = profile / "EBWebView" / "DevToolsActivePort"
    port = int(record.read_text(encoding="ascii").splitlines()[0])
    if not 0 < port < 65536:
        raise ValueError("Invalid WebView2 test port")
    options = webdriver.EdgeOptions()
    options.use_webview = True
    options.debugger_address = f"127.0.0.1:{port}"
    return webdriver.Edge(service=Service(executable_path=str(driver)), options=options)


class Desktop:
    """Bound to the thread that opened the context. Use js() only with trusted test code."""

    def __init__(self, host, app):
        self.host = host
        self.app = app
        self._driver = None
        self._owner = threading.get_ident()

    def _check(self):
        if self._owner != threading.get_ident():
            raise RuntimeError("Use an active desktop context on its owning UI thread")

    def js(self, expression: str, *, window: str = "main"):
        """Evaluate one JavaScript expression, awaiting promises and returning JSON or None."""
        self._check()
        page = self.host.windows[window]
        return page.run(f"(await ({expression})) ?? null")

    def invoke(self, command: str, params: dict | None = None, *, window: str = "main"):
        """Send a real renderer request, preserving capability and isolation checks."""
        if not isinstance(command, str) or (params is not None and not isinstance(params, dict)):
            raise TypeError("Expected a command string and a parameter object")
        args = json.dumps([command, params or {}], allow_nan=False)
        result = self.js(f"window.serpens.invoke(...JSON.parse({json.dumps(args)}))"
                         ".then(value => ({value}), error => ({error: error.message}))", window=window)
        if "error" in result:
            raise InvokeError(result["error"])
        return result.get("value")

    def wait(self, predicate, *, timeout: float = 5, description: str = "test condition"):
        """Pump native events and pending Python calls until a synchronous predicate succeeds."""
        self._check()
        if not callable(predicate) or not 0 < timeout < float("inf"):
            raise ValueError("Expected a predicate and positive finite timeout")
        self.host.wait(predicate, description, timeout=timeout)

    def _run(self, action):
        self._check()
        task = self._executor.submit(action)
        self.host.wait(task.done, "WebDriver command", timeout=None)
        return task.result()

    def drive(self, action):
        """Run a Selenium callback off the UI thread while the native application pumps IPC."""
        if self._driver is None:
            raise RuntimeError("Pass webdriver=path_to_msedgedriver to desktop() on Windows")
        return self._run(lambda: action(self._driver))


@contextmanager
def desktop(project: str | Path, *, mode: str | None = None, visible: bool = False,
            webdriver: str | Path | None = None):
    """Start a source application with a fresh browser profile. Does not isolate app data."""
    if threading.current_thread() is not threading.main_thread():
        raise RuntimeError("Desktop tests require the main thread")
    config = ProjectConfig.load(Path(project), mode=mode)
    target = launcher._target()
    if webdriver is not None:
        if target != "windows" or (config.root.parent / "manifest.json").exists():
            raise ValueError("WebDriver requires a Windows development project")
        webdriver = Path(webdriver).resolve(strict=True)
        if not webdriver.is_file():
            raise ValueError("Expected a WebDriver executable")
    with _project(config) as app, _profile() as profile, ExitStack() as stack:
        plugins = stack.enter_context(prepare_plugins(config, app, platform=target).activate(app))
        host = launcher._host(config, app, profile, launcher._loader(), plugins, visible=visible)
        if webdriver is None:
            stack.enter_context(host)
        else:
            with _webview_arguments():
                stack.enter_context(host)
        plugins.notify("app_ready", host.handle, profile)
        session = Desktop(host, app)
        try:
            if webdriver is not None:
                session._executor = stack.enter_context(ThreadPoolExecutor(max_workers=1))
                session._driver = session._run(lambda: _attach(webdriver, profile))
            yield session
        finally:
            try:
                if session._driver is not None:
                    session._run(session._driver.quit)
            finally:
                session._owner = None
