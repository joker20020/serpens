import os
from pathlib import Path
import sys

import pytest

from serpens.tooling import compiler, native


def test_synced_tools_avoid_secondary_uv_resolution(monkeypatch):
    versions = {"cython": "3.3.2", "setuptools": "84.2.1"}
    monkeypatch.setattr(native.metadata, "version", versions.__getitem__)
    assert native._build_command()[:3] == [sys.executable, "-I", "-B"]
    versions["cython"] = "0.29.37"
    command = native._build_command()
    assert command[:2] == ["uv", "run"]
    assert set(native.BUILD_DEPENDENCIES).issubset(command)


def test_missing_msvc_and_sdk_provide_recovery_steps(monkeypatch, tmp_path):
    monkeypatch.delenv("VSCMD_ARG_TGT_ARCH", raising=False)
    monkeypatch.delenv("ProgramFiles(x86)", raising=False)
    monkeypatch.setattr(compiler.shutil, "which", lambda *args, **kwargs: None)
    with pytest.raises(ValueError, match="MSVC x64.*Windows SDK.*--compiler"):
        compiler._windows(None)
    with pytest.raises(ValueError, match="Invalid Windows compiler path.*SERPENS_CC"):
        compiler._windows(tmp_path / "missing.exe")
    monkeypatch.setattr(compiler, "_msvc_environment", lambda path: {"PATH": str(tmp_path)})
    with pytest.raises(ValueError, match="Missing Windows tools.*rc.exe"):
        compiler._windows(tmp_path)


def test_compiler_flag_overrides_environment_and_initializes_msvc(monkeypatch, tmp_path):
    cl = tmp_path / "custom VS" / "x64" / "cl.exe"
    cl.parent.mkdir(parents=True)
    cl.touch()
    monkeypatch.setenv("SERPENS_CC", str(tmp_path / "bad.exe"))
    monkeypatch.setattr(compiler.sys, "platform", "win32")
    monkeypatch.setattr(compiler, "_msvc_environment", lambda path: {"PATH": "base"})
    monkeypatch.setattr(compiler.shutil, "which", lambda name, path: str(Path(path.split(os.pathsep)[0]) / name))
    with pytest.raises(ValueError, match="bad.exe"):
        compiler.resolve_compiler()
    result = compiler.resolve_compiler(str(cl))
    assert result.executable == cl
    assert result.environment["DISTUTILS_USE_SDK"] == "1"
    assert result.environment["PATH"].split(os.pathsep)[0] == str(cl.parent)


def test_unix_compiler_selection(monkeypatch):
    monkeypatch.setattr(compiler.sys, "platform", "linux")
    monkeypatch.setattr(compiler.shutil, "which", lambda name: sys.executable if name == "custom-cc" else None)
    monkeypatch.setenv("SERPENS_CC", "not-found")
    with pytest.raises(ValueError, match="build-essential.*--compiler"):
        compiler.resolve_compiler()
    result = compiler.resolve_compiler("custom-cc")
    assert result.executable == Path(sys.executable)
    assert str(result.executable) in result.environment["CC"]
