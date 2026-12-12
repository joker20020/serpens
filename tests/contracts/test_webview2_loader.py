import struct

import pytest

from serpens.host.webview2_loader import resolve_loader


def test_default_loader_is_the_bundled_x64_sdk(monkeypatch):
    monkeypatch.delenv("SERPENS_WEBVIEW2_LOADER", raising=False)

    loader = resolve_loader()
    module = loader.read_bytes()
    pe_header = struct.unpack_from("<I", module, 0x3C)[0]
    assert module[:2] == b"MZ"
    assert module[pe_header:pe_header + 6] == b"PE\x00\x00\x64\x86"
    assert loader.with_name("LICENSE.txt").is_file()
    assert loader.with_name("NOTICE.txt").is_file()


def test_loader_honors_an_explicit_override(tmp_path, monkeypatch):
    override = tmp_path / "SDK with spaces" / "WebView2Loader.dll"
    override.parent.mkdir()
    override.touch()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SERPENS_WEBVIEW2_LOADER", str(override.relative_to(tmp_path)))

    assert resolve_loader() == override.resolve()

    override.unlink()
    with pytest.raises(FileNotFoundError, match="SERPENS_WEBVIEW2_LOADER"):
        resolve_loader()
