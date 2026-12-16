"""Build the branded Windows entry point in the private NSIS work directory."""

import json
from pathlib import Path
import shutil
import subprocess

from serpens.distribution.windows import signed
from serpens.tooling.compiler import resolve_compiler


def build_launcher(work, payload, icon, compiler=None):
    compiler = compiler or resolve_compiler()
    environment = compiler.environment
    (work / "target.h").write_text("#define TARGET L" + json.dumps(payload) + "\n", encoding="ascii")
    shutil.copyfile(Path(__file__).with_name("windows_launcher.c"), work / "launcher.c")
    resources = []
    if icon:
        shutil.copyfile(icon, work / "app.ico")
        (work / "app.rc").write_text('1 ICON "app.ico"\n', encoding="ascii")
        rc = shutil.which("rc.exe", path=environment["PATH"])
        subprocess.run([rc, "/nologo", "app.rc"], env=environment, cwd=work, check=True, timeout=60)
        resources.append("app.res")
    subprocess.run([compiler.executable, "/nologo", "/O1", "/MT", "/DUNICODE", "launcher.c", *resources,
                    "user32.lib", "/link", "/SUBSYSTEM:WINDOWS", "/OUT:launcher.exe"],
                   env=environment, cwd=work, check=True, timeout=120)
    return signed(work / "launcher.exe")
