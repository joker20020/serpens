"""Runs only inside the isolated uv build environment, with a private working directory."""

import os
from pathlib import Path
import sysconfig

from setuptools import Distribution, Extension
from Cython.Build import cythonize


def build():
    extensions = {}
    for path in sorted(Path("sources").rglob("*.py")):
        relative = path.relative_to("sources")
        parts = relative.with_suffix("").parts
        if parts[-1] == "__init__" and len(parts) > 1:
            parts = parts[:-1]
        name = ".".join(parts)
        if name in extensions or not all(part.isidentifier() for part in parts):
            raise ValueError(f"Invalid or ambiguous module path: {relative}")
        extensions[name] = path

    modules = cythonize(
        [Extension(name, [str(path)]) for name, path in extensions.items()],
        build_dir="generated", quiet=True,
        compiler_directives={"language_level": 3, "annotation_typing": False, "binding": True,
                             "infer_types": False, "always_allow_keywords": True},
    )
    distribution = Distribution({"name": "serpens-native", "ext_modules": modules})
    command = distribution.get_command_obj("build_ext")
    command.build_lib = "lib"
    command.build_temp = "objects"
    command.parallel = min(4, os.cpu_count() or 1)
    command.ensure_finalized()
    command.run()
    suffix = sysconfig.get_config_var("EXT_SUFFIX")
    for name, path in extensions.items():
        result = Path("output") / path.relative_to("sources").with_suffix(suffix)
        result.parent.mkdir(parents=True, exist_ok=True)
        Path(command.get_ext_fullpath(name)).replace(result)


if __name__ == "__main__":
    build()
