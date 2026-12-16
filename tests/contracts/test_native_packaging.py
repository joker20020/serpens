import json
import os
import subprocess
import sys
import sysconfig
from types import SimpleNamespace

import pytest

from serpens.bundle import stage_project, stage_site, stage_stdlib, write_manifest
from serpens.config import BuildSettings, ProjectConfig
from serpens.tooling import native
from serpens.tooling.collection import dev_only
from serpens.worker import WorkerEntry, WorkerPool


def project(root, settings=""):
    root.mkdir()
    (root / "serpens.toml").write_text('[app]\nentry="backend:create"\n' + settings)
    package = root / "backend"
    package.mkdir()
    (package / "__init__.py").write_text("from .commands import task\n\ndef create(): return task\n")
    (package / "commands.py").write_text(
        "async def task(*, scope: str, number: int):\n    return [scope, number + 1]\n")
    return ProjectConfig.load(root)


@pytest.mark.parametrize("settings", [
    {"python": {"mode": "bytecode"}}, {"python": {"mode": "auto"}}, {"python": {"include_dev": 1}},
    {"python": "source"}, {"python": {"fallback": True}}, {"exclude": ["../other"]},
])
def test_invalid_settings(settings):
    with pytest.raises(ValueError, match="build"):
        BuildSettings.load(settings)


def test_source_package(tmp_path):
    config = project(tmp_path / "project", '[build]\nexclude=["private", "*.log"]\n[build.python]\nmode="source"')
    ignored = ["test/a", "tests/test_api.py", "backend/tests/a", "backend/test_demo.py", "a_test.py",
               "conftest.py", ".env.secret", "secret.key", "private/rules.py", "pyproject.toml", "uv.lock",
               "a.pyc", "a.pyo", "dist/vendor.js.map", "backend/debug.log", "isolation/.serpens-generated",
               "isolation/index.html"]
    for name in ignored + ["brownfield/index.html", "assets/photo.png"]:
        file = config.root / name
        file.parent.mkdir(exist_ok=True, parents=True)
        file.touch()
    app = tmp_path / "app"
    assert stage_project(config, app, None) == {"mode": "source", "compiled_modules": 0}
    assert not any((app / name).exists() for name in ignored)
    for name in ("backend/__init__.py", "backend/commands.py", "brownfield/index.html", "assets/photo.png"):
        assert (app / name).read_bytes() == (config.root / name).read_bytes()
    write_manifest(app, {})
    report = json.loads((app / "manifest.json").read_bytes())
    assert report["sizes"]["backend"]["files"] == 2
    assert report["sizes"]["backend"]["bytes"] == sum(p.stat().st_size for p in (app / "backend").iterdir())


def test_required_files_cannot_be_excluded(tmp_path):
    config = project(tmp_path / "project", '[build]\nexclude=["serpens.toml"]')
    with pytest.raises(ValueError, match="serpens.toml"):
        stage_project(config, tmp_path / "app", None)


def test_cython_is_default_and_never_falls_back(tmp_path, monkeypatch):
    config = project(tmp_path / "project")
    assert config.build.python.mode == "cython"

    def fail(command, **kwargs):
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(native.subprocess, "run", fail)
    monkeypatch.setattr(native, "resolve_compiler", lambda: SimpleNamespace(executable="cc", environment={}))
    with pytest.raises(ValueError, match="Cython build failed"):
        stage_project(config, tmp_path / "stage", None)
    assert (config.root / "backend/commands.py").is_file()


def test_shared_and_unmanaged_dependencies_are_preserved(tmp_path):
    config = project(tmp_path / "project")
    (config.root / "pyproject.toml").touch()
    lock = config.root / "uv.lock"
    lock.write_text("""
[[package]]
name = "project"
source = {virtual = "."}
dependencies = [{name = "library"}]
[package.dev-dependencies]
dev = [{name = "pytest"}]
[[package]]
name = "library"
dependencies = [{name = "shared"}]
[[package]]
name = "pytest"
dependencies = [{name = "shared"}, {name = "dev-child"}]
""")
    assert dev_only(lock) == {"pytest", "dev-child"}
    site = tmp_path / "installed"
    for name in ("library", "shared", "pytest", "unmanaged"):
        info = site / f"{name}-1.dist-info"
        info.mkdir(parents=True)
        (info / "METADATA").write_text(f"Name: {name}\nVersion: 1\n")
        (info / "RECORD").write_text(f"{info.name}/METADATA,,\n{info.name}/RECORD,,\nns/{name}.py,,\n")
        (site / "ns").mkdir(exist_ok=True)
        (site / "ns" / (name + ".py")).touch()
    (site / "ns/tests").mkdir()
    (site / "ns/tests/all.py").touch()
    stage_stdlib(config, site, tmp_path / "stdlib")
    assert not (tmp_path / "stdlib/ns/tests").exists()
    target = tmp_path / "target"
    stage_site(config, site, target)
    assert sorted(p.name for p in (target / "ns").iterdir()) == ["library.py", "shared.py", "unmanaged.py"]
    assert not (target / "pytest-1.dist-info").exists()
    assert (site / "ns/pytest.py").is_file()
    (config.root / "serpens.toml").write_text("[build.python]\ninclude_dev=true\ninclude_dependency_tests=true")
    stage_site(ProjectConfig.load(config.root), site, tmp_path / "all")
    assert (tmp_path / "all/ns/pytest.py").is_file()
    assert (tmp_path / "all/ns/tests/all.py").is_file()


@pytest.mark.skipif(os.getenv("SERPENS_TEST_CYTHON") != "1", reason="Requires uv and native toolchain")
def test_native_package_import_and_worker(tmp_path):
    config = project(tmp_path / "project")
    app = tmp_path / "app"
    assert stage_project(config, app, None) == {"mode": "cython", "compiled_modules": 2}
    suffix = sysconfig.get_config_var("EXT_SUFFIX")
    assert sorted(p.name for p in (app / "backend").iterdir()) == ["__init__" + suffix, "commands" + suffix]
    subprocess.run([sys.executable, "-I", "-B", "-c",
                    "import inspect,sys;sys.path.insert(0,sys.argv[1]);import backend;"
                    "assert inspect.iscoroutinefunction(backend.create())", str(app)], check=True)
    entry = WorkerEntry.from_project("backend.commands:task", app)
    context = SimpleNamespace(cancelled=False, check_cancelled=lambda: None)
    with WorkerPool() as pool:
        assert pool.run(1, entry, {"scope": "main", "number": 2}, ("scope", "main"), context) == ["main", 3]
        assert not pool.active_pids()
    (app / "backend/commands.py").touch()
    with pytest.raises(ValueError, match="one source file"):
        WorkerEntry.from_project("backend.commands:task", app)
