"""Use synced build tools, with an isolated fallback for projects created before native builds."""

from importlib import metadata
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
import tempfile

from serpens.tooling.compiler import resolve_compiler


BUILD_DEPENDENCIES = ("cython>=3.1,<4", "setuptools>=75")


def _build_command():
    script = str(Path(__file__).with_name("_cython.py"))
    try:
        cython = metadata.version("cython").split(".")
        setuptools = metadata.version("setuptools").split(".")
        if int(cython[0]) == 3 and int(cython[1]) >= 1 and int(setuptools[0]) >= 75:
            return [sys.executable, "-I", "-B", script]
    except (metadata.PackageNotFoundError, IndexError, ValueError):
        pass
    args = ["uv", "run", "--quiet", "--no-project", "--isolated", "--python", sys.executable]
    for dependency in BUILD_DEPENDENCIES:
        args.extend(["--with", dependency])
    return [*args, "python", "-I", "-B", script]


def compile_app(app, compiler=None):
    sources = []
    for path in app.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() in (".pyw", ".pyx", ".pxd", ".pxi", ".pyz"):
            raise ValueError(f"Unsupported Python source {path.relative_to(app)}. Use build.exclude or source mode")
        if path.suffix.lower() == ".py":
            sources.append(path)

    if not sources:
        return 0
    suffix = sysconfig.get_config_var("EXT_SUFFIX")
    if sys.implementation.name != "cpython" or not suffix:
        raise ValueError("Cython packaging requires CPython")
    header = Path(sysconfig.get_path("include")) / "Python.h"
    if not header.is_file():
        raise ValueError(f"Missing {header}. Install development headers matching the project's CPython.")
    compiler = compiler or resolve_compiler()
    with tempfile.TemporaryDirectory(prefix="serpens-native-") as directory:
        work = Path(directory)
        for source in sources:
            destination = work / "sources" / source.relative_to(app).with_suffix(".py")
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
        try:
            subprocess.run(_build_command(), cwd=work, env=compiler.environment, check=True)
        except (OSError, subprocess.CalledProcessError) as error:
            raise ValueError(f"Cython build failed with {compiler.executable}. Check the diagnostics above, "
                             "run uv sync or select another compiler with --compiler. "
                             "To ship Python sources explicitly select --python-mode source.") from error
        for source in sources:
            binary = source.with_suffix(suffix)
            native = work / "output" / binary.relative_to(app)
            if binary.exists() or not native.is_file():
                raise ValueError(f"Conflicting or missing native output for {source.relative_to(app)}")
            shutil.copy2(native, binary)
            source.unlink()
    return len(sources)
