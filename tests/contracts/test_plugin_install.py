import sys
import tomllib
from zipfile import ZipFile

import pytest

from serpens import plugin_install


def wheel_with_metadata(path, *, plugin=True):
    dist = "serpens_fixture-0.1.0.dist-info"
    with ZipFile(path, "w") as archive:
        archive.writestr(f"{dist}/METADATA", "Name: serpens-fixture\nVersion: 0.1.0\n")
        if plugin:
            archive.writestr(f"{dist}/entry_points.txt", "[serpens.plugins]\nfixture = fixture:setup\n")
    return path


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "src-serpens"
    root.mkdir()
    (root / "pyproject.toml").write_text('[project]\nname = "app-fixture"\n', encoding="utf-8")
    (root / "uv.lock").write_text("old lock\n", encoding="utf-8")
    (root / "serpens.toml").write_text(
        '# Keep this comment\n[app]\nid = "app-fixture"\n'
        '[plugins.fixture]\ndistribution = "serpens-fixture"\nenabled = false # deliberate\n',
        encoding="utf-8",
    )
    (root / "capabilities.toml").write_text("capabilities = []\n", encoding="utf-8")
    environment = root / ".venv"
    interpreter = environment / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    interpreter.parent.mkdir(parents=True)
    interpreter.touch()
    return root


def test_add_enables_valid_local_wheel_preserving_config_and_grants(project, monkeypatch):
    wheel = wheel_with_metadata(project.parent / "serpens_fixture-0.1.0-py3-none-any.whl")
    monkeypatch.chdir(project.parent)
    calls = []

    def run(args, **kwargs):
        calls.append((args, kwargs["environment"]))

    def preview(config, distribution, platform):
        assert distribution == "serpens-fixture"
        return {"id": "fixture", "distribution": distribution,
                "configuration": plugin_install._configuration(config, "fixture", distribution)[0]}

    monkeypatch.setattr(plugin_install, "_uv", run)
    monkeypatch.setattr(plugin_install, "_preview", preview)
    grants = (project / "capabilities.toml").read_bytes()
    result = plugin_install.add_plugin(project, wheel.name, "windows")
    assert result == "fixture"
    text = (project / "serpens.toml").read_text(encoding="utf-8")
    assert "# Keep this comment" in text and "# deliberate" in text
    assert tomllib.loads(text)["plugins"]["fixture"]["enabled"] is True
    assert (project / "capabilities.toml").read_bytes() == grants
    assert calls == [
        (["add", "--no-sync", str(wheel)], project / ".venv"),
        (["sync", "--locked", "--inexact"], project / ".venv"),
    ]


def test_wheel_without_plugin_entry_is_rejected_before_uv(project, monkeypatch):
    wheel = wheel_with_metadata(project / "serpens_fixture-0.1.0-py3-none-any.whl", plugin=False)
    monkeypatch.setattr(plugin_install, "_uv", lambda *args, **kwargs: pytest.fail("uv should not run"))
    before = (project / "serpens.toml").read_bytes()
    with pytest.raises(ValueError, match="serpens.plugins"):
        plugin_install.add_plugin(project, str(wheel), "windows")
    assert (project / "serpens.toml").read_bytes() == before


def test_preview_rejection_rolls_back_project_metadata(project, monkeypatch):
    before = {name: (project / name).read_bytes()
              for name in ("pyproject.toml", "uv.lock", "serpens.toml", "capabilities.toml")}

    def run(args, **kwargs):
        assert args[0] == "add"
        assert "--no-sync" in args
        for name in ("pyproject.toml", "uv.lock"):
            (project / name).write_text("changed by resolver\n", encoding="utf-8")

    def preview(*args):
        raise ValueError("Invalid plugin manifest")

    monkeypatch.setattr(plugin_install, "_uv", run)
    monkeypatch.setattr(plugin_install, "_preview", preview)
    with pytest.raises(ValueError, match="Invalid plugin manifest"):
        plugin_install.add_plugin(project, "serpens-fixture", "windows")
    assert {name: (project / name).read_bytes() for name in before} == before


def test_locked_sync_failure_restores_metadata_and_retries_existing_environment(project, monkeypatch):
    before = {name: (project / name).read_bytes() for name in ("pyproject.toml", "uv.lock", "serpens.toml")}
    attempts = []
    installed = {"preexisting-extra"}

    def run(args, **kwargs):
        attempts.append(args[0])
        if args[0] == "add":
            (project / "uv.lock").write_text("changed by resolver\n", encoding="utf-8")
        elif args[0] == "sync" and attempts == ["add", "sync"]:
            installed.add("serpens-fixture")
            raise OSError("sync failed")
        elif args[0] == "sync":
            assert args == ["sync", "--locked", "--inexact"]
            assert (project / "uv.lock").read_bytes() == before["uv.lock"]
        else:
            assert args[:3] == ["pip", "uninstall", "--python"]
            assert args[-2:] == ["--", "serpens-fixture"]
            installed.remove("serpens-fixture")

    def preview(config, distribution, platform):
        return {"id": "fixture", "distribution": distribution,
                "configuration": plugin_install._configuration(config, "fixture", distribution)[0]}

    monkeypatch.setattr(plugin_install, "_uv", run)
    monkeypatch.setattr(plugin_install, "_preview", preview)
    monkeypatch.setattr(plugin_install, "_installed", lambda environment: installed.copy())
    with pytest.raises(OSError, match="sync failed"):
        plugin_install.add_plugin(project, "serpens-fixture", "windows")
    assert attempts == ["add", "sync", "sync", "pip"]
    assert installed == {"preexisting-extra"}
    assert {name: (project / name).read_bytes() for name in before} == before


def test_canonical_name_cannot_replace_a_different_existing_plugin(project):
    with pytest.raises(ValueError, match="already points to"):
        plugin_install._configuration(project / "serpens.toml", "fixture", "different-plugin")


def test_can_add_to_an_inline_plugins_table(project):
    config = project / "serpens.toml"
    config.write_text('plugins = {other = {enabled = false}} # keep\n', encoding="utf-8")
    text, _ = plugin_install._configuration(config, "fixture", "serpens-fixture")
    assert "# keep" in text
    assert tomllib.loads(text)["plugins"] == {
        "other": {"enabled": False},
        "fixture": {"distribution": "serpens-fixture", "enabled": True},
    }


def test_version_requirements_keep_the_constraint_and_separate_the_distribution(project):
    assert plugin_install._source(project, "serpens-notes==0.1.0") == (
        "serpens-notes==0.1.0", "serpens-notes",
    )
    assert plugin_install._source(project, "serpens-notes>=0.1.0,<1") == (
        "serpens-notes>=0.1.0,<1", "serpens-notes",
    )
    with pytest.raises(ValueError):
        plugin_install._source(project, "serpens-notes @ https://example.test/third-party.whl#token")


@pytest.mark.parametrize("contents", ['[plugins\n', 'plugins = ["notes"]\n'])
def test_main_reports_malformed_configuration_without_starting_uv(project, monkeypatch, capsys, contents):
    (project / "serpens.toml").write_text(contents, encoding="utf-8")
    monkeypatch.setattr(plugin_install, "_uv", lambda *args, **kwargs: pytest.fail("uv should not run"))
    assert plugin_install.main(["add", "serpens-fixture", "--project", str(project)], "windows") == 1
    assert "Serpens:" in capsys.readouterr().err
