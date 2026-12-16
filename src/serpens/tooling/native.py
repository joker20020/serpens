"""Compile staged application code without installing build tools into the app."""

from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
import tempfile


def compile_app(app):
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
    with tempfile.TemporaryDirectory(prefix="serpens-native-") as directory:
        work = Path(directory)
        for source in sources:
            destination = work / "sources" / source.relative_to(app).with_suffix(".py")
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
        try:
            subprocess.run([
                "uv", "run", "--quiet", "--no-project", "--isolated", "--python", sys.executable,
                "--with", "cython>=3.1,<4", "--with", "setuptools>=75",
                "python", "-I", "-B", str(Path(__file__).with_name("_cython.py")),
            ], cwd=work, check=True)
        except (OSError, subprocess.CalledProcessError) as error:
            raise ValueError("Cython build failed. Check the diagnostics above, uv, CPython headers and "
                             "the C compiler. To ship Python sources explicitly select --python-mode source.") from error
        for source in sources:
            binary = source.with_suffix(suffix)
            native = work / "output" / binary.relative_to(app)
            if binary.exists() or not native.is_file():
                raise ValueError(f"Conflicting or missing native output for {source.relative_to(app)}")
            shutil.copy2(native, binary)
            source.unlink()
    return len(sources)
