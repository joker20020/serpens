import json
from pathlib import Path

import pytest

from serpens.bundle import copy_project, check_site, write_manifest


def test_project_copy_excludes_development_state(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    for name in ("app.py", "serpens.toml"):
        (project / name).write_text("example", encoding="utf-8")
    for name in (".git", ".serpens", ".venv", ".artifacts", "__pycache__"):
        (project / name).mkdir()
        (project / name / "private").touch()
    output = tmp_path / "bundle" / "app"
    copy_project(project, output)
    assert {path.name for path in output.iterdir()} == {"app.py", "serpens.toml"}


def test_site_reports_uncollected_external_path(tmp_path):
    site = tmp_path / "site-packages"
    site.mkdir()
    (site / "local.pth").write_text(str(tmp_path / "outside"), encoding="utf-8")
    with pytest.raises(ValueError, match="local.pth.*outside"):
        check_site(site)


def test_manifest_tracks_contents_without_build_machine_paths(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "value").write_bytes(b"hello")
    write_manifest(tmp_path, {"mode": "brownfield"})
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["mode"] == "brownfield"
    assert manifest["files"] == {
        "app/value": "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"
    }
    assert str(tmp_path) not in json.dumps(manifest)
