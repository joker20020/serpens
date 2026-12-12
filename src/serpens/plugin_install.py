"""Add a locked uv dependency and enable its validated Serpens plugin."""

from argparse import ArgumentParser
from dataclasses import replace
from importlib import metadata
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory, mkstemp

import tomlkit
from tomlkit.exceptions import TOMLKitError
from tomlkit.items import InlineTable

from serpens import App
from serpens.config import ProjectConfig
from serpens.plugins import _canonical, _descriptor, prepare_plugins


def _python(environment):
    return environment / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def _plugin_id(distribution):
    entries = [entry for entry in distribution.entry_points if entry.group == "serpens.plugins"]
    if len(entries) != 1 or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", entries[0].name):
        raise ValueError("Expected exactly one valid serpens.plugins entry point in the distribution")
    return entries[0].name


def _source(project, requirement):
    if requirement.lower().endswith(".whl"):
        path = Path(requirement)
        wheel = next((candidate.resolve() for candidate in (path, project / path) if candidate.is_file()), None)
        if wheel is None:
            raise FileNotFoundError(f"Plugin wheel not found: {path}")
        distributions = tuple(metadata.distributions(path=[str(wheel)]))
        if len(distributions) != 1 or not distributions[0].metadata.get("Name"):
            raise ValueError(f"Expected one distribution in {wheel.name}")
        _plugin_id(distributions[0])
        return str(wheel), distributions[0].metadata["Name"]
    match = re.fullmatch(
        r"([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)(?:\s*[=<>!~(][A-Za-z0-9.*+!_=<>~(), \t-]*)?",
        requirement,
    )
    if match is None:
        raise ValueError("Expected a Python distribution name with an optional version constraint or a local .whl file")
    return requirement, match[1]


def _configuration(path, plugin_id, distribution):
    document = tomlkit.parse(path.read_bytes().decode("utf-8"))
    plugins = document.setdefault("plugins", tomlkit.table())
    table = tomlkit.inline_table() if isinstance(plugins, InlineTable) else tomlkit.table()
    specification = plugins.setdefault(plugin_id, table)
    existing = specification.get("distribution")
    if existing is not None and (
        not isinstance(existing, str) or _canonical(existing) != _canonical(distribution)
    ):
        raise ValueError(f"Plugin {plugin_id} already points to {existing}")
    specification["distribution"] = existing or distribution
    specification["enabled"] = True
    return tomlkit.dumps(document), specification


def _probe(project, distribution, platform, result):
    """Inspect the resolved plugin and proposed registry in the staging interpreter."""
    from serpens.__main__ import load_app

    matches = [
        package for package in metadata.distributions()
        if _canonical(package.metadata.get("Name", "")) == _canonical(distribution)
    ]
    if len(matches) != 1:
        raise ValueError(f"Expected one installed distribution {distribution}")
    installed = matches[0]
    name = installed.metadata["Name"]
    plugin_id = _plugin_id(installed)
    configuration, specification = _configuration(Path(project) / "serpens.toml", plugin_id, name)
    process_commands = specification.get("process_commands", [])
    _descriptor(plugin_id, installed, platform, process_commands)

    config = ProjectConfig.load(Path(project))
    effective_plugins = dict(config.plugins)
    effective_plugins[plugin_id] = name
    effective_process_commands = dict(config.process_commands)
    effective_process_commands[plugin_id] = tuple(process_commands)
    proposed = replace(config, plugins=tuple(effective_plugins.items()),
                       process_commands=tuple(effective_process_commands.items()))
    prepare_plugins(proposed, load_app(config) if config.entry else App(), platform=platform)
    Path(result).write_text(json.dumps({"id": plugin_id, "configuration": configuration}), encoding="utf-8")


def _uv(args, *, project, environment):
    uv = shutil.which("uv")
    if uv is None:
        raise FileNotFoundError("Install uv before managing Serpens plugins")
    env = os.environ.copy()
    env.pop("UV_PROJECT", None)
    env.pop("VIRTUAL_ENV", None)
    env["UV_PROJECT_ENVIRONMENT"] = str(environment)
    subprocess.run([uv, *args], cwd=project, env=env, check=True)


def _preview(configuration, distribution, platform):
    config = ProjectConfig.load(configuration.parent)
    existing = config.environment()
    project = existing.parent
    system_packages = any(
        "".join(line.lower().split()) == "include-system-site-packages=true"
        for line in (existing / "pyvenv.cfg").read_text(encoding="utf-8").splitlines()
    )
    with TemporaryDirectory(prefix="plugin-preview-", dir=project / ".serpens") as temporary:
        environment = Path(temporary) / "env"
        create = ["venv", "--python", sys._base_executable]
        if system_packages:
            create.append("--system-site-packages")
        _uv([*create, str(environment)], project=project, environment=environment)
        _uv(["sync", "--locked"], project=project, environment=environment)
        result = Path(temporary) / "plugin.json"
        check = subprocess.run(
            [str(_python(environment)), "-I", "-X", "utf8", "-c",
             "from serpens.plugin_install import _probe; import sys; _probe(*sys.argv[1:])",
             str(config.root), distribution, platform, str(result)],
            cwd=config.root, stderr=subprocess.PIPE, encoding="utf-8", errors="replace", check=False,
        )
        if check.returncode:
            details = check.stderr.strip().splitlines()
            reason = f": {details[-1]}" if details else ""
            raise ValueError(f"Could not validate {distribution} as a Serpens plugin{reason}")
        return json.loads(result.read_text(encoding="utf-8"))


def _write(path, content):
    descriptor, filename = mkstemp(dir=path.parent)
    temporary = Path(filename)
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(content)
        if path.exists():
            shutil.copymode(path, temporary)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _installed(environment):
    if sys.platform == "win32":
        sites = [environment / "Lib/site-packages"]
    else:
        sites = list((environment / "lib").glob("python*/site-packages"))
    return {
        _canonical(name)
        for distribution in metadata.distributions(path=[str(site) for site in sites])
        if (name := distribution.metadata.get("Name"))
    }


def _locked_add(config, platform, source, name):
    environment = config.environment()
    project = environment.parent
    files = (project / "pyproject.toml", project / "uv.lock")
    if not _python(environment).is_file() or not all(file.is_file() for file in files):
        raise ValueError(f"Run uv sync in {project} before installing a plugin")
    configuration = config.root / "serpens.toml"
    state = project / ".serpens"
    state.mkdir(exist_ok=True)
    lock = state / "plugin-install.lock"
    try:
        lock.touch(exist_ok=False)
    except FileExistsError as error:
        raise ValueError(f"Another plugin installation holds {lock}") from error
    try:
        original = {file: file.read_bytes() for file in files}
        previous_config = configuration.read_bytes()
        previous_installed = None
        try:
            _uv(["add", "--no-sync", source], project=project, environment=environment)
            plugin = _preview(configuration, name, platform)
            previous_installed = _installed(environment)
            _uv(["sync", "--locked", "--inexact"], project=project, environment=environment)
            if configuration.read_bytes() != previous_config:
                raise ValueError("serpens.toml changed during installation. Retry with the updated configuration")
            updated_config = plugin["configuration"].encode("utf-8")
            if updated_config != previous_config:
                _write(configuration, updated_config)
            return plugin["id"]
        except BaseException:
            for file, content in original.items():
                if not file.is_file() or file.read_bytes() != content:
                    _write(file, content)
            if previous_installed is not None:
                try:
                    _uv(["sync", "--locked", "--inexact"], project=project, environment=environment)
                    added = sorted(_installed(environment) - previous_installed)
                    if added:
                        _uv(["pip", "uninstall", "--python", str(_python(environment)), "--", *added],
                            project=project, environment=environment)
                except (OSError, subprocess.CalledProcessError) as error:
                    raise ValueError(f"Restored project files. Run uv sync --locked in {project}: {error}") from error
            raise
    finally:
        lock.unlink()


def add_plugin(project, requirement, platform):
    config = ProjectConfig.load(project)
    if not (config.root / "serpens.toml").is_file():
        raise ValueError(f"No serpens.toml in {config.root}")
    source, name = _source(config.root, requirement)
    return _locked_add(config, platform, source, name)


def main(argv, platform):
    parser = ArgumentParser(prog="serpens plugin")
    commands = parser.add_subparsers(dest="action", required=True)
    add = commands.add_parser("add", help="Install and enable a Serpens plugin using uv")
    add.add_argument("distribution_or_wheel")
    add.add_argument("--project", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    try:
        project = args.project.resolve()
        if (project / "src-serpens" / "serpens.toml").is_file():
            project /= "src-serpens"
        config = ProjectConfig.load(project)
        environment = config.environment().resolve()
        interpreter = _python(environment)
        if not interpreter.is_file() or not (environment.parent / "uv.lock").is_file():
            raise ValueError(f"Run uv sync in {environment.parent} before installing a plugin")
        if Path(sys.prefix).resolve() != environment:
            return subprocess.call([str(interpreter), "-I", "-m", "serpens", "plugin", *argv])
        plugin = add_plugin(project, args.distribution_or_wheel, platform)
        print(f"Enabled Serpens plugin {plugin}. Window capabilities can be managed in {config.authority}.")
        return 0
    except (AttributeError, KeyError, OSError, TypeError, ValueError, TOMLKitError,
            subprocess.CalledProcessError) as error:
        print(f"Serpens: {error}", file=sys.stderr)
        return 1
