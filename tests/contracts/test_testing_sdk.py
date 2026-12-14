"""Development-only launch guards require no native GUI or Selenium dependency."""

from concurrent.futures import ThreadPoolExecutor
import os
import sys
from types import SimpleNamespace

import pytest

from serpens import testing
from serpens.config import ProjectConfig
from serpens.scaffold import create_project


@pytest.fixture
def project(tmp_path):
    return create_project(tmp_path / "sdk-demo", template="vanilla", desktop_only=False,
                          framework_wheel=None, npm_cli=None) / "src-serpens"


def test_project_cleanup_preserves_interpreter_and_venv(project, monkeypatch):
    entry = SimpleNamespace()
    monkeypatch.setitem(sys.modules, "app", entry)
    original = list(sys.path)
    package = SimpleNamespace(__file__=str(project / ".venv" / "lib" / "thirdparty.py"))
    config = ProjectConfig.load(project)
    with pytest.raises(RuntimeError, match="expected failure"):
        with testing._project(config) as app:
            assert "app.ping" in app.commands
            assert sys.modules["app"] is not entry
            monkeypatch.setitem(sys.modules, "thirdparty", package)
            raise RuntimeError("expected failure")
    assert sys.modules["app"] is entry
    assert sys.modules["thirdparty"] is package
    assert sys.path == original


def test_no_installed_or_cross_platform_webdriver(project, monkeypatch):
    monkeypatch.setattr(testing.launcher, "_target", lambda: "linux")
    with pytest.raises(ValueError, match="Windows development"):
        with testing.desktop(project, webdriver="unavailable"):
            pytest.fail()
    monkeypatch.setattr(testing.launcher, "_target", lambda: "windows")
    (project.parent / "manifest.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="Windows development"):
        with testing.desktop(project, webdriver="unavailable"):
            pytest.fail()


def test_webview_options_are_temporary_and_exclusive(monkeypatch):
    key = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"
    monkeypatch.delenv(key, raising=False)
    monkeypatch.delenv("WEBVIEW2_USER_DATA_FOLDER", raising=False)
    with pytest.raises(RuntimeError, match="isolated"):
        with testing._webview_arguments():
            assert os.environ[key] == "--remote-debugging-address=127.0.0.1 --remote-debugging-port=0"
            with testing._webview_arguments():
                pytest.fail()
    assert key not in os.environ
    monkeypatch.setenv(key, "--existing")
    with pytest.raises(RuntimeError, match="isolated"):
        with testing._webview_arguments():
            pytest.fail()
    assert os.environ[key] == "--existing"


def test_requires_main_thread_and_finite_wait(project):
    def run():
        with testing.desktop(project):
            pytest.fail()
    with ThreadPoolExecutor(max_workers=1) as worker, pytest.raises(RuntimeError, match="main thread"):
        worker.submit(run).result()
    test = testing.Desktop(None, None)
    for timeout in [0, float("inf"), float("nan")]:
        with pytest.raises(ValueError, match="timeout"):
            test.wait(lambda: True, timeout=timeout)
