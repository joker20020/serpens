from pathlib import Path

import pytest

from serpens.config import ProjectConfig
from serpens.ipc.authority import Authority, Peer


def test_project_loads_default_windows_and_rejects_escaping_paths(tmp_path: Path):
    config = ProjectConfig.load(tmp_path)
    assert config.mode == "brownfield"
    assert config.windows == ("main", "settings")
    (tmp_path / "serpens.toml").write_text(
        '[security.ipc]\nmode = "isolation"\nisolation_dir = "../elsewhere"\n', encoding="utf-8"
    )
    with pytest.raises(ValueError, match="isolation_dir"):
        ProjectConfig.load(tmp_path)


def test_project_uses_nearest_uv_project_environment(tmp_path: Path):
    (tmp_path / "pyproject.toml").touch()
    project = tmp_path / "examples" / "notes"
    project.mkdir(parents=True)
    assert ProjectConfig.load(project).environment() == tmp_path / ".venv"
    (project / "pyproject.toml").touch()
    assert ProjectConfig.load(project).environment() == project / ".venv"


def test_compiles_permission_groups_and_reports_unknown_permissions():
    base = b'''
[permission_sets]
reader = ["notes:read"]
[[capabilities]]
windows = ["main"]
platforms = ["windows"]
origin = "app"
[[capabilities.grants]]
permission = "reader"
allow = ["personal"]
'''
    parsed = Authority.parse(base, permissions={"notes:read"}, windows={"main"})
    assert parsed.allows(Peer("main", "windows", "app"), "notes:read", "personal")
    with pytest.raises(ValueError, match="Unknown permission"):
        Authority.parse(base.replace(b"notes:read", b"notes:typo"), permissions={"notes:read"})
    with pytest.raises(ValueError, match="cycle"):
        Authority.parse(base.replace(b"notes:read", b"reader"), permissions={"notes:read"})
    with pytest.raises(ValueError, match="platforms"):
        Authority.parse(base.replace(b'["windows"]', b'["windwos"]'))
