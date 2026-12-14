"""Exercise user-facing SDK entry points against the actual operating-system engine."""

import os
import sys

import pytest

from serpens.scaffold import create_project
from serpens.testing import InvokeError, desktop


def test_desktop_sdk(native, tmp_path):
    project = create_project(tmp_path / "desktop-test", template="vanilla", desktop_only=False,
                             framework_wheel=None, npm_cli=None) / "src-serpens"
    driver = os.getenv("SERPENS_TEST_EDGEDRIVER") if native.desktop == "windows" else None
    original = list(sys.path)
    previous = sys.modules.get("app")
    with desktop(project, mode=native.mode, webdriver=driver) as test:
        host = test.host
        actual = host.actual_desktop if native.platform == "linux" else "windows"
        native.report.update(actual_desktop=actual, actual_mode=host.mode, engine=host.engine_version,
                             webdriver=bool(driver))
        assert host.engine_version and host.mode == native.mode and actual == native.desktop
        test.wait(lambda: test.js("document.readyState === 'complete'"))
        assert test.js("Promise.resolve(42)") == 42
        assert test.js("undefined") is None
        name = "'\\你好"
        assert test.invoke("app.ping", {"scope": "desktop", "name": name}) == {"message": f"Hello, {name}!"}
        with pytest.raises(InvokeError, match="PERMISSION_DENIED"):
            test.invoke("app.ping", {"scope": "denied", "name": name})
        with pytest.raises(TimeoutError, match="bounded"):
            test.wait(lambda: False, timeout=0.05, description="bounded")
        if driver:
            assert "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS" not in os.environ
            assert test.drive(lambda browser: browser.execute_script(
                "return window.serpens.invoke('app.ping', {scope:'desktop', name:'WebDriver'})"
            )) == {"message": "Hello, WebDriver!"}
        else:
            with pytest.raises(RuntimeError, match="webdriver"):
                test.drive(lambda _: None)
        native.report["trace"] = list(host.trace)
    with pytest.raises(RuntimeError):
        test.js("1")
    assert not host.profile.exists()
    assert sys.path == original and sys.modules.get("app") is previous
