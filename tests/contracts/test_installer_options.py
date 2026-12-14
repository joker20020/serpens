import hashlib
import json
import os

import pytest

from serpens.build_windows import _script, build_installer
from serpens.windows_pages import prepare_licenses
from serpens.config import BuildSettings, ProjectConfig


def project(root, mode="both", required=True):
    (root / "licenses").mkdir(exist_ok=True)
    (root / "licenses/default.txt").write_bytes(b'Example $ "license"')
    (root / "licenses/中文 许可.txt").write_bytes("许可条款".encode())
    (root / "serpens.toml").write_text(f"""
[build.windows.installer]
languages = ["zh-CN", "en-US"]
default_language = "en-US"
show_language_selector = true
install_mode = "{mode}"
[build.windows.installer.translations.zh-CN]
desktop = '创建 "$桌面" 快捷方式'
scope = "测试安装范围"
[build.license]
default = "licenses/default.txt"
localized = {{ "zh-CN" = "licenses/中文 许可.txt" }}
version = "2026.1"
require_acceptance = {str(required).lower()}
""", encoding="utf-8")
    return ProjectConfig.load(root)


@pytest.mark.parametrize("options", [
    {"languages": []}, {"languages": ["es"]}, {"languages": ["en-US"] * 2},
    {"languages": ["zh-CN"], "default_language": "en-US"},
    {"install_mode": "admin"}, {"show_language_selector": 1},
    {"translations": {"en-US": {"bogus": "hi"}}},
    {"translations": {"en-US": {"desktop": "  "}}},
    {"translations": {"en-US": {"desktop": "bad\nlabel"}}},
])
def test_invalid_options(options):
    with pytest.raises(ValueError):
        BuildSettings.load({"windows": {"installer": options}})


@pytest.mark.parametrize("file,content", [("../escape.txt", b"text"), ("missing", None),
                                           ("blank", b"  "), ("bad", b"\xff"), ("nul", b"a\0b")])
def test_license_must_be_project_text(tmp_path, file, content):
    root = tmp_path / "app"
    root.mkdir()
    if content is not None:
        (root / file).write_bytes(content)
    (root / "serpens.toml").write_text(f'[build.license]\ndefault = "{file}"')
    with pytest.raises(ValueError, match="license"):
        ProjectConfig.load(root)


def test_default_license_fallback_and_optional_consent(tmp_path):
    (tmp_path / "terms").write_bytes(b"same terms")
    settings = BuildSettings.load({"license": {"default": "terms"},
                                   "windows": {"installer": {"languages": ["zh-CN", "en-US"]}}}, tmp_path)
    info = prepare_licenses(tmp_path, settings, "1.2.3", tmp_path)
    assert info["sha256"]["zh-CN"] == info["sha256"]["en-US"]
    assert info["version"] == "1.2.3"
    script = _script(tmp_path, tmp_path / "app.exe", "demo", "1.2.3", "payload-test",
                     settings=settings, licenses=info)
    assert "MUI_PAGE_LICENSE" not in script and "MUI_LANGDLL_DISPLAY" not in script
    assert "/SERPENS-ACCEPT-LICENSE" not in script


def test_scope_languages_and_consent(tmp_path):
    config = project(tmp_path)
    assert config.installation("installer")["scope"] == "both"
    assert config.installation("bundle")["scope"] == "portable"
    script = _script(tmp_path.parent, tmp_path / "setup.exe", "demo", "1.0.0", "payload-test",
                     settings=config.build, licenses=prepare_licenses(tmp_path, config.build, "1.0.0", tmp_path))
    assert 'MUI_LANGUAGE "SimpChinese"' in script and 'MUI_LANGUAGE "English"' in script
    assert 'MUI_LANGDLL_DISPLAY' in script
    assert 'MUI_PAGE_LICENSE' in script
    assert 'StrCpy $Init_scope "测试安装范围"' in script
    assert 'MB_YESNOCANCEL|MB_ICONQUESTION "$Init_scope"' in script
    assert 'SetShellVarContext all' in script and 'RequestExecutionLevel user' in script
    assert 'WriteRegStr SHCTX' in script
    assert script.index("/SERPENS-ACCEPT-LICENSE=") < script.index("File /r")
    assert script.index("runtime_ready:") < script.index('"InstallScope"')
    assert '创建 $\\"$$桌面$\\" 快捷方式' in script


@pytest.mark.skipif(os.name != "nt" or not os.getenv("SERPENS_MAKENSIS"), reason="Requires NSIS")
@pytest.mark.parametrize("mode,required", [("currentUser", False), ("both", True), ("perMachine", True)])
def test_compile_installer(tmp_path, mode, required):
    bundle = tmp_path / "bundle"
    root = bundle / "app"
    root.mkdir(parents=True)
    config = project(root, mode, required)
    (bundle / "manifest.json").write_text("{}")
    output = build_installer(bundle, tmp_path / "setup.exe", "demo", "1.0.0", settings=config.build)
    info = json.loads(output.with_suffix(".licenses.json").read_text(encoding="utf-8"))
    assert info["require_acceptance"] is required
    assert info["version"] == "2026.1"
    assert info["sha256"]["zh-CN"] == hashlib.sha256("许可条款".encode()).hexdigest()
    assert info["sha256"]["en-US"] == hashlib.sha256((root / "licenses/default.txt").read_bytes()).hexdigest()
