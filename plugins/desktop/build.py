"""Build independent Serpens desktop plugin wheels without checking in duplicate manifests."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from serpens.extensions.catalog import CATALOG

PLUGIN_VERSION = "0.1.0"


def schema(**fields):
    properties = ", ".join(f'{key} = {{ type = "{value}" }}' for key, value in fields.items())
    return ('{ type = "object", additionalProperties = false, properties = { ' + properties
            + ' }, required = ' + json.dumps(list(fields)) + ' }')


def manifest(name):
    spec = CATALOG[name]
    lines = [f'id = "{name}"', 'plugin_api = 1', 'command_api = 1', f'platforms = {json.dumps(spec.platforms)}']
    for command in spec.commands.split():
        operation = f"{name}.{command}"
        lines.extend([f'[commands."{operation}"]', 'input = ' + schema(scope="string", params="object"),
                      'output = ' + schema(ok="boolean", code="string", value="object"),
                      f'[permissions."{name}:{command}"]', f'commands = ["{operation}"]',
                      'scope = { kind = "exact-set", argument = "scope" }'])
    if spec.event:
        event = name + "." + spec.event
        if name in ("cli", "singleinstance"):
            payload = schema(requestId="string", route="string", kind="string", value="string")
            key = "route"
        else:
            payload = schema(scope="string", value="object")
            key = "scope"
        lines.extend([f'[events."{event}"]', 'payload = ' + payload, f'[permissions."{name}:listen"]',
                      f'events = ["{event}"]', f'scope = {{ kind = "exact-set", argument = "{key}" }}'])
    return "\n".join(lines) + "\n"


def build(name, out):
    with TemporaryDirectory(prefix="serpens-plugin-") as directory:
        root = Path(directory)
        module = "serpens_" + name
        package = root / "src" / module
        package.mkdir(parents=True)
        dependencies = ["serpens-desktop>=0.4.0", *CATALOG[name].dependencies]
        (root / "pyproject.toml").write_text(f"""[project]
name = "serpens-{name}"
version = "{PLUGIN_VERSION}"
description = "Serpens desktop plugin for {name}"
requires-python = ">=3.11"
dependencies = {json.dumps(dependencies)}
[project.entry-points."serpens.plugins"]
{name} = "{module}:create"
[build-system]
requires = ["hatchling>=1.27"]
build-backend = "hatchling.build"
""", encoding="utf-8")
        (package / "__init__.py").write_text(
            f'from serpens.extensions.base import Plugin\n\ndef create():\n    return Plugin("{name}")\n',
            encoding="utf-8")
        (package / "serpens-plugin.toml").write_text(manifest(name), encoding="utf-8")
        subprocess.run(["uv", "build", "--wheel", "--out-dir", out.resolve(), root], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path, default=Path(".artifacts/desktop-plugins"))
    parser.add_argument("plugins", nargs="*")
    args = parser.parse_args()
    for name in args.plugins or CATALOG:
        if name not in CATALOG:
            parser.error(f"Unsupported plugin {name}")
        build(name, args.out_dir)
