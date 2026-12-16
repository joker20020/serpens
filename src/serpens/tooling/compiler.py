"""Find a host C toolchain without changing the parent process or the packaged app."""

from dataclasses import dataclass, field
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys


@dataclass(frozen=True)
class Compiler:
    executable: Path
    environment: dict[str, str] = field(repr=False)


_WINDOWS_HELP = (
    "Install Visual Studio Build Tools with 'Desktop development with C++' (MSVC x64 and Windows SDK). "
    "Use an x64 Developer Command Prompt or set --compiler / SERPENS_CC to the Visual Studio installation "
    "directory, vcvars64.bat or x64 cl.exe."
)


def _visual_studio():
    finder = shutil.which("vswhere.exe")
    if not finder:
        base = os.environ.get("ProgramFiles(x86)")
        if not base:
            raise ValueError(_WINDOWS_HELP)
        finder = Path(base) / "Microsoft Visual Studio/Installer/vswhere.exe"
    location = subprocess.check_output(
        [str(finder), "-latest", "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
         "-property", "installationPath", "-utf8"], encoding="utf-8", timeout=20).strip()
    if not location:
        raise ValueError(_WINDOWS_HELP)
    return Path(location)


def _msvc_environment(location):
    script = location if location.name.lower() == "vcvars64.bat" else None
    if not script:
        for directory in (location, *location.parents):
            candidate = directory / "VC/Auxiliary/Build/vcvars64.bat"
            if candidate.is_file():
                script = candidate
                break
    if not script or not script.is_file():
        raise ValueError(f"Cannot locate vcvars64.bat for {location}. {_WINDOWS_HELP}")
    # Keep paths out of the command text, including when the VS directory contains spaces.
    command = 'cmd.exe /d /u /s /c ""%SERPENS_VCVARS%" >nul && set"'
    result = subprocess.run(command, executable=os.environ["COMSPEC"], check=True, timeout=60,
                            env={**os.environ, "SERPENS_VCVARS": str(script)}, stdout=subprocess.PIPE)
    values = {}
    for line in result.stdout.decode("utf-16le").splitlines():
        key, separator, value = line.partition("=")
        if separator and key:
            values[key.upper()] = value
    if values.get("VSCMD_ARG_TGT_ARCH") != "x64":
        raise ValueError(f"Could not initialize the x64 environment from {script}. {_WINDOWS_HELP}")
    values.pop("SERPENS_VCVARS", None)
    return values


def _windows(selected):
    environment = os.environ.copy()
    location = Path(selected).expanduser().resolve() if selected else None
    if location and not (location.is_dir() or location.is_file() and location.name.lower() in ("cl.exe", "vcvars64.bat")):
        raise ValueError(f"Invalid Windows compiler path: {location}. {_WINDOWS_HELP}")
    if location or environment.get("VSCMD_ARG_TGT_ARCH") != "x64" or not shutil.which("cl.exe"):
        try:
            environment = _msvc_environment(location or _visual_studio())
        except (OSError, subprocess.SubprocessError) as error:
            raise ValueError(f"MSVC detection failed: {error}. {_WINDOWS_HELP}") from error
    if location and location.is_file() and location.name.lower() == "cl.exe":
        if location.parent.name.lower() != "x64":
            raise ValueError(f"Expected an x64 cl.exe: {location}. {_WINDOWS_HELP}")
        environment["PATH"] = str(location.parent) + os.pathsep + environment["PATH"]
    tools = {name: shutil.which(name, path=environment.get("PATH", "")) for name in ("cl.exe", "link.exe", "rc.exe")}
    missing = [name for name, path in tools.items() if not path]
    if missing:
        raise ValueError(f"Missing Windows tools: {', '.join(missing)}. {_WINDOWS_HELP}")
    environment["DISTUTILS_USE_SDK"] = "1"
    return Compiler(Path(tools["cl.exe"]), environment)


def resolve_compiler(selected=None):
    selected = selected or os.getenv("SERPENS_CC")
    if sys.platform == "win32":
        return _windows(selected)
    environment = os.environ.copy()
    if selected:
        candidate = shutil.which(os.path.expanduser(selected))
    elif environment.get("CC", "").strip():
        command = shlex.split(environment["CC"])
        candidate = shutil.which(command[0]) if command else None
    else:
        candidate = shutil.which("clang" if sys.platform == "darwin" else "cc") or shutil.which("gcc")
    if not candidate:
        install = ("Install Xcode Command Line Tools with xcode-select --install." if sys.platform == "darwin"
                   else "On Ubuntu install build-essential and python3-dev.")
        raise ValueError(f"C compiler not found: {selected or environment.get('CC', 'cc')}. {install} "
                         "Use --compiler or SERPENS_CC to specify the compiler executable.")
    executable = Path(candidate).absolute()
    if selected or not environment.get("CC", "").strip():
        environment["CC"] = shlex.quote(str(executable))
    return Compiler(executable, environment)
