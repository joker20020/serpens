"""Provision the Microsoft WebView2 Evergreen Runtime on Windows when needed."""

import ctypes
from http.client import HTTPException
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

from serpens.config import WebView2Settings


# Microsoft WebView2 Samples uses this link for the Evergreen bootstrapper.
BOOTSTRAPPER_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
DOWNLOAD_LIMIT = 8 * 1024 * 1024
_EVERGREEN_CLIENT = r"Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"


class WebView2RuntimeMissing(OSError):
    """The WebView2 probe found no Evergreen Runtime."""


def probe_runtime(loader: Path) -> str:
    from .win32 import webview2_version

    version = webview2_version(loader)
    if not version:
        raise OSError("The WebView2 loader returned no runtime version")
    if version.casefold().endswith((" beta", " dev", " canary")) and not _evergreen_registered():
        raise WebView2RuntimeMissing("An Edge preview channel is available, but WebView2 Evergreen Runtime is missing")
    return version


def _evergreen_registered() -> bool:
    import winreg

    for root, view in ((winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY), (winreg.HKEY_CURRENT_USER, 0)):
        try:
            with winreg.OpenKey(root, _EVERGREEN_CLIENT, 0, winreg.KEY_READ | view) as key:
                version, kind = winreg.QueryValueEx(key, "pv")
        except FileNotFoundError:
            continue
        if kind == winreg.REG_SZ and re.fullmatch(r"[0-9]+(?:\.[0-9]+){3}", version) and version.strip("0."):
            return True
    return False


def ensure_runtime(loader: Path, settings=WebView2Settings()) -> str:
    try:
        return probe_runtime(loader)
    except WebView2RuntimeMissing:
        pass

    with tempfile.TemporaryDirectory(prefix="serpens-webview2-") as directory:
        installer = Path(directory) / "MicrosoftEdgeWebview2Setup.exe"
        _download_bootstrapper(installer, settings)
        _verify_microsoft_signature(installer, settings)
        _run_bootstrapper(installer, settings)

    try:
        return probe_runtime(loader)
    except WebView2RuntimeMissing as error:
        raise OSError("WebView2 Evergreen Runtime is still unavailable after setup") from error


class _HTTPSRedirects(HTTPRedirectHandler):
    max_redirections = 3

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).scheme != "https":
            raise URLError("Microsoft's WebView2 bootstrapper redirected outside HTTPS")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _download_bootstrapper(installer: Path, settings=WebView2Settings()) -> None:
    deadline = time.monotonic() + settings.download_timeout_seconds
    downloaded = 0
    try:
        opener = build_opener(_HTTPSRedirects())
        with opener.open(BOOTSTRAPPER_URL, timeout=settings.request_timeout_seconds) as response, installer.open("xb") as file:
            while True:
                chunk = response.read1(64 * 1024)
                if time.monotonic() > deadline:
                    raise TimeoutError("download exceeded the time limit")
                if not chunk:
                    break
                downloaded += len(chunk)
                if downloaded > DOWNLOAD_LIMIT:
                    raise OSError("download exceeded the size limit")
                file.write(chunk)
        if not downloaded:
            raise OSError("empty download")
    except (OSError, HTTPException) as error:
        raise OSError(f"Could not download Microsoft's WebView2 Evergreen bootstrapper: {error}") from error


def _system_powershell() -> Path:
    from .win32 import W, api, kernel
    from ctypes import wintypes

    get_directory = api(kernel, "GetSystemDirectoryW", wintypes.UINT, W, wintypes.UINT)
    buffer = ctypes.create_unicode_buffer(32768)
    length = get_directory(buffer, len(buffer))
    if not 0 < length < len(buffer):
        raise OSError("Could not find the Windows system directory")
    return Path(buffer.value) / "WindowsPowerShell" / "v1.0" / "powershell.exe"


def _verify_microsoft_signature(installer: Path, settings=WebView2Settings()) -> None:
    powershell = _system_powershell()
    command = r"""
$ErrorActionPreference = 'Stop'
Import-Module "$PSHOME\Modules\Microsoft.PowerShell.Security\Microsoft.PowerShell.Security.psd1"
$signature = Microsoft.PowerShell.Security\Get-AuthenticodeSignature -LiteralPath $env:SERPENS_WEBVIEW2_BOOTSTRAPPER
if ($signature.Status -ne 'Valid' -or $null -eq $signature.SignerCertificate -or
    $signature.SignerCertificate.GetNameInfo('SimpleName', $false) -cne 'Microsoft Corporation') {
    exit 1
}
exit 0
"""
    environment = {
        **os.environ,
        "PSMODULEPATH": str(powershell.parent / "Modules"),
        "SERPENS_WEBVIEW2_BOOTSTRAPPER": str(installer),
    }
    try:
        result = subprocess.run(
            [str(powershell), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command],
            env=environment, timeout=settings.signature_timeout_seconds, capture_output=True, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise OSError("Could not verify the WebView2 bootstrapper's Authenticode signature") from error
    if result.returncode != 0:
        raise OSError("The WebView2 bootstrapper lacks a valid Microsoft Authenticode signature")


def _run_bootstrapper(installer: Path, settings=WebView2Settings()) -> None:
    try:
        result = subprocess.run(
            [str(installer), "/silent", "/install"], timeout=settings.install_timeout_seconds, check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise OSError("Microsoft's WebView2 Evergreen Runtime setup timed out") from error
    except OSError as error:
        raise OSError(f"Could not start Microsoft's WebView2 Evergreen Runtime setup: {error}") from error
    if result.returncode != 0:
        raise OSError(f"Microsoft's WebView2 Evergreen Runtime setup returned status {result.returncode}")
