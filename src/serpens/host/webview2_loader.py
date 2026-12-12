"""Locate the x64 WebView2 SDK Loader shipped with Serpens."""

import os
from pathlib import Path


def resolve_loader() -> Path:
    override = os.getenv("SERPENS_WEBVIEW2_LOADER")
    if override:
        loader = Path(override)
        if not loader.is_file():
            raise FileNotFoundError(f"SERPENS_WEBVIEW2_LOADER does not point to a file: {loader}")
        return loader.resolve(strict=True)

    loader = Path(__file__).with_name("webview2_sdk") / "WebView2Loader.dll"
    if not loader.is_file():
        raise FileNotFoundError("The bundled x64 WebView2 Loader is missing. Reinstall serpens-desktop.")
    return loader
