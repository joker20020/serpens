from argparse import ArgumentParser
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys

from serpens import App
from serpens.config import ProjectConfig
from serpens.ipc.authority import Peer
from serpens.plugins import prepare_plugins


def load_app(config: ProjectConfig) -> App:
    if config.entry is None:
        raise ValueError("Set app.entry in serpens.toml")
    module, _, factory = config.entry.partition(":")
    sys.path.insert(0, str(config.root))
    app = getattr(importlib.import_module(module), factory)()
    if not isinstance(app, App):
        raise TypeError("app.entry must create a Serpens App")
    return app


def main() -> int:
    parser = ArgumentParser(prog="python -m serpens")
    parser.add_argument("action", choices=("dev", "doctor"))
    parser.add_argument("--project", type=Path, default=Path.cwd())
    args = parser.parse_args()
    try:
        if sys.platform != "win32":
            raise ValueError("This build supports the Windows host")
        config = ProjectConfig.load(args.project)
        environment = config.environment().resolve()
        if Path(sys.prefix).resolve() != environment:
            python = environment / "Scripts" / "python.exe"
            if not python.is_file():
                raise ValueError(f"Create the project environment at {environment} with uv sync")
            return subprocess.call([str(python), "-m", "serpens", *sys.argv[1:]])
        app = load_app(config)
        plan = prepare_plugins(config, app, platform="windows")
        loader_env = os.getenv("SERPENS_WEBVIEW2_LOADER")
        if not loader_env:
            raise ValueError("Set SERPENS_WEBVIEW2_LOADER to the WebView2 SDK loader")
        loader = Path(loader_env).resolve(strict=True)
        if args.action == "doctor":
            from serpens.host.win32 import webview2_version

            print(json.dumps({
                "python": sys.executable,
                "venv": sys.prefix,
                "ipc_version": 1,
                "mode": config.mode,
                "host": "windows",
                "webview2": webview2_version(loader),
                "plugins": [
                    {"id": plugin.id, "distribution": plugin.distribution, "version": plugin.version,
                     "requires": plugin.requires,
                     "process_commands": [name for name, op in plugin.commands.items() if op.worker]}
                    for plugin in plan.entries
                ],
                "windows": {
                    label: plan.authority.describe(Peer(label, "windows", "app")) for label in config.windows
                },
            }, ensure_ascii=False, indent=2))
        else:
            from serpens.host.windows import WindowsApp

            with plan.activate(app) as plugins:
                with WindowsApp(
                    loader, config.root, config.root / ".serpens" / "webview2", config.mode,
                    commands=app.commands, topics=app.topics, plugins=plugins, visible=True, trace_limit=1024,
                ) as host:
                    host.serve()
        return 0
    except (AttributeError, ImportError, OSError, TypeError, ValueError, TimeoutError) as error:
        print(f"Serpens: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
