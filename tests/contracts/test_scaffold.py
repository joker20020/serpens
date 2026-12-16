import json
from pathlib import Path
import sys
import tomllib

import pytest

from serpens.__main__ import main
from serpens.config import ProjectConfig
from serpens.tooling.native import BUILD_DEPENDENCIES


@pytest.mark.parametrize("template", ["vue", "react", "vanilla"])
def test_starter_syncs_native_build_dependencies(tmp_path, monkeypatch, template):
    root = tmp_path / "native-starter"
    monkeypatch.setattr(sys, "argv", ["serpens", "init", str(root), "--template", template])
    assert main() == 0
    desktop = root / "src-serpens"
    project = tomllib.loads((desktop / "pyproject.toml").read_text(encoding="utf-8"))
    settings = tomllib.loads((desktop / "serpens.toml").read_text(encoding="utf-8"))
    assert project["dependency-groups"]["dev"] == list(BUILD_DEPENDENCIES)
    assert len(project["project"]["dependencies"]) == 1
    assert settings["build"]["python"]["mode"] == "cython"
    assert "--compiler" in (root / "README.md").read_text(encoding="utf-8")
    assert not (desktop / ".venv").exists() and not (desktop / "uv.lock").exists()


@pytest.mark.parametrize(("template", "source", "dependency"), [
    ("vue", "src/App.vue", "vue"),
    ("react", "src/App.tsx", "react"),
])
def test_vite_project_preserves_official_frontend_and_uses_local_packages(tmp_path, monkeypatch,
                                                                       template, source, dependency):
    destination = tmp_path / "Desktop Sample"
    wheel = tmp_path / "serpens_desktop-0.1.0-py3-none-any.whl"
    wheel.touch()
    cli = tmp_path / "serpens-app-cli-0.1.0.tgz"
    cli.touch()
    api = tmp_path / "serpens-app-api.tgz"
    api.touch()
    monkeypatch.setattr(sys, "argv", ["serpens", "init", str(destination), "--template", template,
                                     "--framework-wheel", str(wheel), "--npm-cli", str(cli), "--npm-api", str(api)])

    assert main() == 0

    desktop = destination / "src-serpens"
    config = ProjectConfig.load(desktop)
    project = tomllib.loads((desktop / "pyproject.toml").read_text(encoding="utf-8"))
    package = json.loads((destination / "package.json").read_text(encoding="utf-8"))
    assert config.package_id == "desktop-sample"
    assert config.entry == "app:create_app"
    assert config.verify == "app:verify_roundtrip"
    assert config.mode == "brownfield"
    assert config.environment() == desktop / ".venv"
    assert config.isolation_dir.joinpath("frame.js").is_file()
    assert config.title == "Desktop Sample"
    assert config.windows_icon == desktop / "icons/serpens.ico"
    assert config.linux_icon == desktop / "sdk/serpens.png"
    assert config.windows_icon.read_bytes().startswith(b"\0\0\1\0")
    assert config.linux_icon.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert 'id="serpens-startup"' in (desktop / "sdk/startup.html").read_text(encoding="utf-8")
    assert (desktop / "sdk/startup.css").is_file()
    assert project["project"]["dependencies"][0].startswith("serpens-desktop==")
    assert Path(project["tool"]["uv"]["sources"]["serpens-desktop"]["path"]) == wheel
    assert package["scripts"]["serpens"] == "serpens"
    assert package["devDependencies"]["@serpens-app/cli"] == f"file:{cli.as_posix()}"
    assert package["dependencies"]["@serpens-app/api"] == f"file:{api.as_posix()}"
    assert dependency in package["dependencies"]
    assert (destination / source).is_file()
    assert (destination / "LICENSE-vite.txt").is_file()
    assert not (desktop / "brownfield").exists()
    assert not (desktop / ".venv").exists()
    assert not (desktop / "uv.lock").exists()


def test_vanilla_scaffold_can_run_both_modes_without_a_frontend_build(tmp_path, monkeypatch):
    destination = tmp_path / "vanilla"
    monkeypatch.setattr(sys, "argv", ["serpens", "init", str(destination), "--template", "vanilla"])

    assert main() == 0

    desktop = destination / "src-serpens"
    brownfield = (desktop / "brownfield/index.html").read_text(encoding="utf-8")
    isolation = (desktop / "isolation/index.html").read_text(encoding="utf-8")
    assert "frame-src 'none'" in brownfield
    assert "frame-src https://isolation.serpens.invalid" in isolation
    assert "https://sdk.serpens.invalid/desktop.js" in brownfield
    for html in (brownfield, isolation):
        assert 'id="serpens-startup"' in html
        assert 'href="https://sdk.serpens.invalid/startup.css"' in html
        assert "img-src https://sdk.serpens.invalid" in html
    assert not (destination / "package.json").exists()
    assert not (desktop / ".venv").exists()
    assert not (desktop / "uv.lock").exists()


def test_desktop_only_preserves_the_existing_frontend(tmp_path, monkeypatch):
    root = tmp_path / "Existing"
    root.mkdir()
    html = root / "index.html"
    html.write_text("<main>Existing frontend</main>", encoding="utf-8")
    args = ["serpens", "init", str(root), "--desktop-only"]
    monkeypatch.setattr(sys, "argv", args)

    assert main() == 0
    assert html.read_text(encoding="utf-8") == "<main>Existing frontend</main>"
    assert (root / "src-serpens/serpens.toml").is_file()
    existing_app = root / "src-serpens/app.py"
    existing_app.write_text("# developer edits", encoding="utf-8")
    assert main() != 0
    assert existing_app.read_text(encoding="utf-8") == "# developer edits"


def test_app_can_use_the_framework_name_without_a_uv_self_dependency(tmp_path, monkeypatch):
    destination = tmp_path / "Serpens Desktop"
    monkeypatch.setattr(sys, "argv", ["serpens", "init", str(destination), "--template", "vanilla"])

    assert main() == 0

    desktop = destination / "src-serpens"
    project = tomllib.loads((desktop / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["name"] == "serpens-desktop-app"
    assert ProjectConfig.load(desktop).package_id == "serpens-desktop"


def test_scaffold_recovers_from_a_temporary_windows_rename_lock(tmp_path, monkeypatch):
    destination = tmp_path / "retry-app"
    rename = Path.rename
    attempts = []

    def rename_once_locked(source, target):
        attempts.append(target)
        if len(attempts) == 1:
            error = PermissionError("Temporary directory is still in use")
            error.winerror = 5
            raise error
        return rename(source, target)

    monkeypatch.setattr(Path, "rename", rename_once_locked)
    monkeypatch.setattr(sys, "argv", ["serpens", "init", str(destination), "--template", "vanilla"])
    assert main() == 0
    assert attempts == [destination, destination]
    assert (destination / "src-serpens/serpens.toml").is_file()
