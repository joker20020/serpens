from argparse import ArgumentParser
from dataclasses import asdict, replace
import hashlib
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys

from serpens import App
from serpens.activation import Inbox, parse_open
from serpens.ipc.authority import Peer
from serpens.config import ProjectConfig
from serpens.plugins import prepare_plugins
from serpens.notification_identity import enabled as notifications_enabled


def _target():
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "linux":
        return "linux"
    if sys.platform == "darwin":
        return "macos"
    raise ValueError("Serpens supports Windows, Ubuntu and macOS desktops")


def _import_callable(entry):
    module, _, name = entry.partition(":")
    return getattr(importlib.import_module(module), name)


def load_app(config: ProjectConfig) -> App:
    if config.entry is None:
        raise ValueError("Set app.entry in serpens.toml")
    sys.path.insert(0, str(config.root))
    app = _import_callable(config.entry)()
    if not isinstance(app, App):
        raise TypeError("app.entry must create a Serpens App")
    app._bind_desktop(config)
    return app


def _loader():
    if sys.platform != "win32":
        return None
    from serpens.host.webview2_loader import resolve_loader

    return resolve_loader()


def _notification_diagnostics(config, plan):
    from serpens.notification_identity import load_plugin
    return load_plugin(plan).diagnostics(config)


def _diagnose(config, plan, loader):
    target = _target()
    if target == "windows":
        from serpens.host.webview2_runtime import probe_runtime
        version, display = probe_runtime(loader), "windows"
    elif target == "macos":
        from serpens.host.macos import engine_info
        version, display = engine_info()
    else:
        from serpens.host.linux import engine_info
        version, display = engine_info()
    return {
        "python": sys.executable, "prefix": sys.prefix, "ipc_version": 1,
        "identifier": config.identifier,
        **({"notifications": _notification_diagnostics(config, plan)} if notifications_enabled(config) else {}),
        "mode": config.mode, "host": target, "desktop": display, "engine": version,
        "origins": dict(zip(("app", "sdk", "isolation"), config.origins.hosts)),
        "runtime": asdict(config.runtime), "build": asdict(config.build), "webview2": asdict(config.webview2),
        "decorations": config.decorations, "tray": asdict(config.tray),
        "window_size": [config.width, config.height], "startup_timeout_ms": config.startup_timeout_ms,
        "plugins": [
            {"id": plugin.id, "distribution": plugin.distribution, "version": plugin.version,
             "requires": plugin.requires,
             "process_commands": [name for name, op in plugin.commands.items() if op.worker]}
            for plugin in plan.entries
        ],
        "windows": {label: plan.authority.describe(Peer(label, target, "app")) for label in config.windows},
    }


def _host(config, app, profile, loader, plugins, *, visible=False):
    options = dict(commands=app.commands, topics=app.topics, plugins=plugins,
                   visible=visible, trace_limit=config.runtime.trace_limit, tray_items=app.tray_items)
    if _target() == "windows":
        from serpens.host.windows import WindowsApp
        return WindowsApp(loader, config.root, profile, config.mode, **options)
    if _target() == "macos":
        from serpens.host.macos import MacApp
        return MacApp(config.root, profile, config.mode, **options)
    from serpens.host.linux import LinuxApp
    return LinuxApp(config.root, profile, config.mode, **options)


def _launch(config, plan, app, profile, loader, *, verify=False, inbox=None, devtools=False):
    with plan.activate(app) as plugins:
        host = _host(config, app, profile, loader, plugins, visible=not verify)
        host.devtools = devtools
        with host:
            if verify:
                if not config.verify:
                    raise ValueError("The project has no app.verify release check")
                details = _import_callable(config.verify)(host)
                return {"checks": details, "engine": host.engine_version,
                        "desktop": getattr(host, "actual_desktop", "windows")}
            if inbox is not None:
                host.activation = inbox
                if notifications_enabled(config):
                    inbox.notifications = app.plugin("notifications")
            plugins.notify("app_ready", host.handle, profile)
            host.serve()


def _data_home():
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


def _display_error(error, *, installed=False):
    message = f"Serpens: {error}"
    if installed and sys.platform == "win32" and sys.stderr is None:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, "Serpens", 0x10)
    else:
        print(message, file=sys.stderr)


def installed_main(bundle):
    parser = ArgumentParser()
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--doctor", action="store_true")
    action.add_argument("--verify", action="store_true")
    action.add_argument("--check-runtime", action="store_true")
    action.add_argument("--ensure-runtime", action="store_true")
    action.add_argument("--serpens-clean-cache", action="store_true")
    action.add_argument("--serpens-uninstall-cleanup", action="store_true")
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--report", type=Path)
    # Shell data never goes through the maintenance option parser.
    business = sys.argv[1:2] == ["--serpens-args"]
    external = business or sys.argv[1:2] == ["--serpens-open"]
    args = parser.parse_args([] if external else None)
    try:
        if args.check_runtime or args.ensure_runtime:
            if sys.platform != "win32":
                raise ValueError("The WebView2 Runtime commands require Windows")
            from serpens.host.webview2_runtime import ensure_runtime, probe_runtime

            loader = bundle / "tools" / "WebView2Loader.dll"
            if args.ensure_runtime:
                ensure_runtime(loader, ProjectConfig.load(bundle / "app").webview2)
            else:
                probe_runtime(loader)
            return 0
        manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
        config = ProjectConfig.load(bundle / "app", mode=manifest["mode"])
        if "python_build" in manifest:
            python = replace(config.build.python, mode=manifest["python_build"]["mode"])
            config = replace(config, build=replace(config.build, python=python))
        if args.serpens_clean_cache or args.serpens_uninstall_cleanup:
            from serpens.distribution.cleanup import clean_data
            if args.serpens_uninstall_cleanup and "autostart" in dict(config.plugins):
                from serpens.extensions.launch import remove_autostart
                remove_autostart(config)
            clean_data(config, _data_home())
            return 0
        if business and ("cli", "serpens-cli") not in config.plugins:
            return 10
        if sys.platform != "win32":
            from serpens.distribution.activation import launch
            values = ["arguments", *sys.argv[2:]] if business else sys.argv[2:] if external else None
            return launch(bundle, config, args, values, _run_installed, _data_home())
        if business:
            from serpens.extensions.launch import parse_arguments
            events = [parse_arguments(config, sys.argv[2:])]
        elif external and sys.argv[2:3] == ["notification"]:
            if not notifications_enabled(config) or len(sys.argv) != 4 or sys.platform != "win32":
                return 10
            from serpens_notifications import claim
            events = [claim(config, sys.argv[3])]
        else:
            events = parse_open(config, sys.argv[2:]) if external else []
        if not args.doctor and not args.verify and sys.platform == "win32" and (
                events or config.activation.single_instance):
            directory = _data_home() / config.package_id / "activation" if config.activation.single_instance else None
            with Inbox(config.activation, directory, config.identifier) as inbox:
                if not inbox.primary and not events:
                    events = [("focus", "", "")]
                if events and not inbox.enqueue(events):
                    return 11
                if not inbox.primary:
                    return 0
                return _run_installed(bundle, config, args, inbox)
        return _run_installed(bundle, config, args, None)
    except Exception as error:
        if external:
            return 10
        _display_error(error, installed=True)
        return 1


def _run_installed(bundle, config, args, inbox):
    try:
        app = load_app(config)
        plan = prepare_plugins(config, app, platform=_target())
        loader = bundle / "tools" / "WebView2Loader.dll" if sys.platform == "win32" else None
        profile = (args.profile or (_data_home() / config.package_id / "desktop")).resolve()
        if args.doctor or args.verify:
            report = _diagnose(config, plan, loader)
            if args.verify:
                report.update(_launch(config, plan, app, profile, loader, verify=True))
            report["manifest_sha256"] = hashlib.sha256((bundle / "manifest.json").read_bytes()).hexdigest()
            report["status"] = "passed"
            serialized = json.dumps(report, ensure_ascii=True, indent=2) + "\n"
            if args.report:
                args.report.write_text(serialized, encoding="utf-8")
            if sys.stdout is not None:
                print(serialized, end="")
        else:
            _launch(config, plan, app, profile, loader, inbox=inbox)
        return 0
    except Exception as error:
        _display_error(error, installed=True)
        return 1


def main() -> int:
    if sys.argv[1:2] == ["icon"]:
        from serpens.tooling.build import make_icons
        options = ArgumentParser(prog="serpens icon")
        options.add_argument("source", type=Path)
        options.add_argument("--output", type=Path, default=Path("icons"))
        icon = options.parse_args(sys.argv[2:])
        try:
            print(make_icons(icon.source, icon.output))
            return 0
        except (OSError, ValueError) as error:
            _display_error(error)
            return 1
    if sys.argv[1:2] == ["init"]:
        from serpens.scaffold import main as initialize

        return initialize(sys.argv[2:])
    if sys.argv[1:2] == ["plugin"]:
        from serpens.plugin_install import main as plugins

        return plugins(sys.argv[2:], _target())
    parser = ArgumentParser(
        prog="serpens", epilog="Run serpens init --help or serpens plugin --help for more commands."
    )
    parser.add_argument("action", choices=("dev", "doctor", "build"))
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument("--mode", choices=("brownfield", "isolation"))
    parser.add_argument("--python-mode", choices=("cython", "source"), help="Override build.python.mode")
    parser.add_argument("--compiler", help="Visual Studio directory, x64 cl.exe or Unix C compiler (SERPENS_CC)")
    parser.add_argument("--format", choices=("bundle", "installer", "deb", "app", "dmg", "pkg", "mas", "appimage",
                                                  "rpm", "flatpak", "snap", "aur", "msi", "msix"))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--dev-profile", type=Path)
    parser.add_argument("--devtools", action="store_true", help="Enable the Windows development inspector")
    parser.add_argument("--verify", action="store_true", help="Run the app's native smoke check with dev")
    args = parser.parse_args()
    if args.python_mode and args.action != "build":
        parser.error("--python-mode requires build")
    if args.compiler is not None and (not args.compiler.strip() or args.action == "dev"):
        parser.error("--compiler requires a path and build or doctor")
    if (args.devtools or args.dev_profile) and args.action != "dev":
        parser.error("--devtools requires dev")
    if args.verify and args.action != "dev":
        parser.error("--verify is only supported by dev")
    try:
        target = _target()
        config = ProjectConfig.load(args.project, mode=args.mode)
        if args.python_mode:
            python = replace(config.build.python, mode=args.python_mode)
            config = replace(config, build=replace(config.build, python=python))
        environment = config.environment().resolve()
        if Path(sys.prefix).resolve() != environment:
            python = environment / ("Scripts/python.exe" if target == "windows" else "bin/python")
            if not python.is_file():
                raise ValueError(f"Create the project environment at {environment} with uv sync")
            return subprocess.call([str(python), "-I", "-m", "serpens", *sys.argv[1:]])
        app = load_app(config)
        plan = prepare_plugins(config, app, platform=target)
        loader = _loader()
        if args.action == "doctor":
            from serpens.bundle import check_site
            from serpens.tooling.compiler import resolve_compiler
            import sysconfig

            report = _diagnose(config, plan, loader)
            try:
                compiler = resolve_compiler(args.compiler)
                report["compiler"] = {"available": True, "path": str(compiler.executable)}
            except ValueError as error:
                report["compiler"] = {"available": False, "error": str(error)}
            try:
                check_site(Path(sysconfig.get_path("purelib")))
            except ValueError as error:
                report["uncollected"] = [str(error)]
            else:
                report["uncollected"] = []
            print(json.dumps(report, ensure_ascii=False, indent=2))
        elif args.action == "build":
            from serpens.bundle import build

            format = args.format or {"windows": "installer", "macos": "app", "linux": "deb"}[target]
            print(build(config, plan, args.output or Path(config.build.output_dir), format, loader, args.compiler))
        else:
            if target == "windows":
                from serpens.host.webview2_runtime import ensure_runtime

                ensure_runtime(loader, config.webview2)
            profile = args.dev_profile or config.root / ".serpens" / "desktop"
            report = _launch(config, plan, app, profile, loader, verify=args.verify, devtools=args.devtools)
            if args.verify:
                print(json.dumps(report, ensure_ascii=True))
        return 0
    except (AttributeError, ImportError, OSError, TypeError, ValueError, TimeoutError, subprocess.SubprocessError) as error:
        _display_error(error)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
