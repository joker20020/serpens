"""Build the branded Windows entry point in the private NSIS work directory."""

import json
import os
from pathlib import Path
import shutil
import subprocess

from serpens.distribution.windows import signed


def build_launcher(work, payload, icon):
    environment = os.environ.copy()
    commands = ["@echo off"]
    if not (shutil.which("cl.exe") and shutil.which("rc.exe") and environment.get("VSCMD_ARG_TGT_ARCH") == "x64"):
        finder = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
        if not finder.is_file():
            raise ValueError("Windows installers require Visual Studio C++ Build Tools and the Windows SDK")
        location = subprocess.check_output(
            [str(finder), "-latest", "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
             "-property", "installationPath", "-utf8"], encoding="utf-8").strip()
        if not location:
            raise ValueError("Install the Visual Studio C++ x64 toolchain and Windows SDK")
        environment["SERPENS_VCVARS"] = str(Path(location) / "VC/Auxiliary/Build/vcvars64.bat")
        commands.append('call "%SERPENS_VCVARS%" >nul || exit /b 1')
    (work / "target.h").write_text("#define TARGET L" + json.dumps(payload) + "\n", encoding="ascii")
    shutil.copyfile(Path(__file__).with_name("windows_launcher.c"), work / "launcher.c")
    resources = ""
    if icon:
        shutil.copyfile(icon, work / "app.ico")
        (work / "app.rc").write_text('1 ICON "app.ico"\n', encoding="ascii")
        commands.append("rc.exe /nologo app.rc || exit /b 1")
        resources = " app.res"
    commands.append("cl.exe /nologo /O1 /MT /DUNICODE launcher.c" + resources +
                    " user32.lib /link /SUBSYSTEM:WINDOWS /OUT:launcher.exe")
    (work / "build.cmd").write_text("\n".join(commands) + "\n", encoding="ascii")
    subprocess.run([os.environ["ComSpec"], "/d", "/c", "build.cmd"], env=environment, cwd=work,
                   check=True, timeout=120)
    return signed(work / "launcher.exe")
