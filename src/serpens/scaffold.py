"""Create applications from the templates carried by the Python distribution."""

from argparse import ArgumentParser
from importlib import metadata, resources
import json
from pathlib import Path
import re
import tempfile
import sys

from serpens._files import publish_directory
from serpens.config import DEFAULT_APP_VERSION, DEFAULT_HEIGHT, DEFAULT_WIDTH, RuntimeSettings
from serpens.origins import DEFAULT_ORIGINS
from serpens.tooling.native import BUILD_DEPENDENCIES


DISTRIBUTION = "serpens-desktop"
NPM_CLI = "@serpens-app/cli"
NPM_API = "@serpens-app/api"
TEMPLATES = ("vue", "react", "vanilla")
_DESKTOP_IGNORES = ".venv/\n.serpens/\n.artifacts/\n__pycache__/\n"
_ENVIRONMENT_HELP = """In `src-serpens/`, run `uv sync` to create the project's virtual environment and lockfile.
On Ubuntu 24.04, first run `uv venv --python /usr/bin/python3 --system-site-packages`
so the environment can load the desktop's GI bindings.
"""
_BUILD_HELP = """
## Compile the desktop app

`uv sync` installs Cython and setuptools as development dependencies. The default
`cython` mode compiles the app's Python files to native extensions. Install the
compiler on the development machine.

- Windows x64 requires Visual Studio Build Tools with Desktop development with C++
  and the Windows SDK. Install NSIS for the installer or set `SERPENS_MAKENSIS`.
- On Ubuntu run `sudo apt install build-essential python3-dev`.
- On macOS install Xcode Command Line Tools with `xcode-select --install`.

Run `uv run --no-sync serpens doctor` in `src-serpens/` to check compiler detection.
Use `--compiler` or `SERPENS_CC` to select a Visual Studio directory or x64
`cl.exe` on Windows, or a C compiler executable on Linux and macOS.
Use `--format bundle --python-mode source` for a Windows or Linux directory build
without a C compiler. This includes Python source files.
"""


def _app_id(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not slug:
        raise ValueError("Choose a project directory name containing letters or numbers")
    return slug if len(slug) >= 2 and slug[0].isalpha() else f"app-{slug}"


def _copy_template(source, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    for item in source.iterdir():
        if item.name == "__pycache__":
            continue
        name = {"_gitignore": ".gitignore", "_oxlintrc.json": ".oxlintrc.json"}.get(item.name, item.name)
        target = destination / name
        if item.is_dir():
            _copy_template(item, target)
        else:
            data = item.read_bytes()
            if target.suffix in {".html", ".js"}:
                for token, value in (
                    ("APP_ORIGIN", DEFAULT_ORIGINS.app),
                    ("SDK_ORIGIN", DEFAULT_ORIGINS.sdk),
                    ("ISOLATION_ORIGIN", DEFAULT_ORIGINS.isolation),
                    ("REQUEST_TIMEOUT_MS", str(RuntimeSettings.request_timeout_ms)),
                    ("STARTUP_NOTICE_MS", str(RuntimeSettings.startup_notice_ms)),
                ):
                    data = data.replace(f"__SERPENS_{token}__".encode(), value.encode())
            target.write_bytes(data)


def _desktop(root, templates, app_id, title, version, wheel):
    _copy_template(templates.joinpath("desktop"), root)
    (root / ".gitignore").write_text(_DESKTOP_IGNORES, encoding="utf-8")
    project_name = f"{app_id}-app" if app_id == DISTRIBUTION else app_id
    project = (
        f'[project]\nname = "{project_name}"\nversion = "{DEFAULT_APP_VERSION}"\nrequires-python = ">=3.11"\n'
        f'dependencies = ["{DISTRIBUTION}=={version}"]\n'
        f'\n[dependency-groups]\ndev = {json.dumps(BUILD_DEPENDENCIES)}\n'
    )
    if wheel is not None:
        project += f'\n[tool.uv.sources]\n{DISTRIBUTION} = {{ path = {json.dumps(wheel.as_posix())} }}\n'
    (root / "pyproject.toml").write_text(project, encoding="utf-8")
    (root / "serpens.toml").write_text(
        f'[app]\nid = "{app_id}"\nversion = "{DEFAULT_APP_VERSION}"\nentry = "app:create_app"\n'
        f'width = {DEFAULT_WIDTH}\nheight = {DEFAULT_HEIGHT}\n'
        f'title = {json.dumps(title, ensure_ascii=False)}\n'
        'verify = "app:verify_roundtrip"\nwindows = ["main"]\n'
        '\n[app.icon]\nwindows = "icons/serpens.ico"\nlinux = "sdk/serpens.png"\n'
        '\n[build.python]\nmode = "cython"\n',
        encoding="utf-8",
    )


def _frontend(root, templates, template, app_id, cli, api):
    _copy_template(templates.joinpath(template), root)
    package_path = root / "package.json"
    package = json.loads(package_path.read_text(encoding="utf-8"))
    package["name"] = app_id
    package["scripts"]["serpens"] = "serpens"
    package["devDependencies"][NPM_CLI] = cli
    package["dependencies"][NPM_API] = api
    package_path.write_text(json.dumps(package, indent=2) + "\n", encoding="utf-8")
    with (root / ".gitignore").open("a", encoding="utf-8") as ignore:
        ignore.write("\n# Desktop build outputs\nsrc-serpens/brownfield/\nsrc-serpens/isolation/\n.artifacts/\n")
    (root / "LICENSE-vite.txt").write_bytes(templates.joinpath("LICENSE-vite.txt").read_bytes())
    with (root / "README.md").open("a", encoding="utf-8") as readme:
        readme.write(
            "\n## Run the desktop app\n\n" + _ENVIRONMENT_HELP
            + "From the project root, run `npm install` and `npm run serpens dev`.\n"
            + "Run `npm run serpens build` to package the desktop app.\n"
            + "Edit `src-serpens/sdk/startup.html` and `startup.css` to customize the desktop startup page.\n"
            + "Run `npm run serpens -- plugin add <name-or-wheel>` to install a Serpens plugin.\n"
            + _BUILD_HELP
            + "\nRun `npm run serpens -- build --format bundle` from the project root.\n"
        )


def _npm_spec(spec, name):
    path = Path(spec.removeprefix("file:"))
    if spec.startswith("file:") or path.suffix == ".tgz":
        if not path.is_file():
            raise ValueError(f"{name} archive not found: {path}")
        return "file:" + path.resolve().as_posix()
    return spec


def create_project(directory: Path, *, template: str, desktop_only: bool,
                   framework_wheel: Path | None, npm_cli: str | None, npm_api: str | None = None) -> Path:
    directory = directory.resolve()
    target = directory / "src-serpens" if desktop_only else directory
    if desktop_only and not directory.is_dir():
        raise ValueError(f"Existing frontend directory not found: {directory}")
    if target.exists():
        raise FileExistsError(f"Project path already exists: {target}")
    app_id = _app_id(directory.name)
    wheel = framework_wheel.resolve(strict=True) if framework_wheel is not None else None
    if wheel is not None and (wheel.suffix != ".whl" or not wheel.is_file()):
        raise ValueError("--framework-wheel must point to a local wheel")
    version = metadata.version(DISTRIBUTION)
    cli = _npm_spec(npm_cli, NPM_CLI) if npm_cli is not None else version
    api = _npm_spec(npm_api, NPM_API) if npm_api is not None else version

    templates = resources.files("serpens").joinpath("templates")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".serpens-init-", dir=target.parent) as temporary:
        staged = Path(temporary) / "project"
        desktop = staged if desktop_only else staged / "src-serpens"
        _desktop(desktop, templates, app_id, directory.name, version, wheel)
        if not desktop_only:
            if template == "vanilla":
                _copy_template(templates.joinpath("vanilla"), desktop)
                startup = (desktop / "sdk/startup.html").read_text(encoding="utf-8")
                for mode in ("brownfield", "isolation"):
                    index = desktop / mode / "index.html"
                    html = index.read_text(encoding="utf-8")
                    index.write_text(html.replace("<!-- serpens-startup -->", startup.rstrip()), encoding="utf-8")
                    (index.parent / ".serpens-generated").write_text("Generated by Serpens.\n", encoding="utf-8")
                (staged / "README.md").write_text(
                    f"# {app_id}\n\n" + _ENVIRONMENT_HELP
                    + "From `src-serpens/`, run `uv run --no-sync serpens dev` to open the app.\n"
                    + "Edit the startup markup in `brownfield/index.html` and `isolation/index.html`.\n"
                    + "Run `uv run --no-sync serpens plugin add <name-or-wheel>` to install a Serpens plugin.\n"
                    + _BUILD_HELP
                    + "\nRun `uv run --no-sync serpens build --format bundle` in `src-serpens/`.\n",
                    encoding="utf-8",
                )
            else:
                _frontend(staged, templates, template, app_id, cli, api)
        publish_directory(staged, target)
    return target


def main(argv=None):
    parser = ArgumentParser(prog="serpens init", description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?")
    parser.add_argument("--template", choices=TEMPLATES, default="vue")
    parser.add_argument("--desktop-only", action="store_true")
    parser.add_argument("--framework-wheel", type=Path)
    parser.add_argument("--npm-cli")
    parser.add_argument("--npm-api")
    args = parser.parse_args(argv)
    if args.directory is None and not args.desktop_only:
        parser.error("Provide a directory for the new application")
    try:
        path = create_project(args.directory or Path.cwd(), template=args.template,
                              desktop_only=args.desktop_only, framework_wheel=args.framework_wheel,
                              npm_cli=args.npm_cli, npm_api=args.npm_api)
    except (OSError, ValueError) as error:
        print(f"Serpens: {error}", file=sys.stderr)
        return 1
    print(path)
    desktop = path if args.desktop_only else path / "src-serpens"
    print(f"Run uv sync in {desktop} to prepare the project environment.")
    return 0
