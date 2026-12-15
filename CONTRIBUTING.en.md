# Contributing to Serpens

[简体中文](CONTRIBUTING.md)

Bug reports, fixes, features, and documentation improvements are welcome. If you are building an application with Serpens, start with the distribution quickstart. [Quickstart](docs/quickstart.md)

## Report an issue or propose a change

Search GitHub Issues for an existing report. When opening an issue, include the Serpens version or commit, Python version, and operating system. For desktop issues, include the template, IPC mode, and whether Ubuntu is running Wayland or X11. Add the commands, expected result, actual result, and a minimal reproduction when available. Remove credentials and personal data from logs you share. [GitHub Issues](https://github.com/joker20020/serpens/issues)

For changes to the public API, IPC protocol, or capability model, explain the use case and compatibility impact in an issue. [Architecture](docs/architecture.md) · [IPC and permissions](docs/ipc-security.md)

## Set up the development environment

Fork the repository, then clone your fork and create a branch from `main`. Replace `YOUR-USERNAME` with your GitHub username.

```bash
git clone https://github.com/YOUR-USERNAME/serpens.git
cd serpens
git switch -c fix/example main
```

Use Git, uv, and Python 3.11 or later. Use Node.js 24 for the npm CLI, scaffold, and template tests. Windows 11 x64 uses WebView2 Evergreen. Serpens provides the x64 Loader, and installer builds use NSIS. On Ubuntu 24.04 x86_64, prepare a virtual environment that can load the system GI bindings. [Platform setup](docs/release.md#构建前准备)

```bash
# Ubuntu only, from the repository root
sudo apt-get install python3-gi gir1.2-gtk-4.0 gir1.2-webkit-6.0
uv venv --python /usr/bin/python3 --system-site-packages
```

Run `uv sync --locked` from the repository root on either platform.

## Find the code

| Path | Purpose |
| --- | --- |
| [`src/serpens/`](src/serpens/) | Python framework, native hosts, IPC, permissions, and packaging |
| [`scaffold.py`](src/serpens/scaffold.py) and [`templates/`](src/serpens/templates/) | Scaffolding logic and Vue, React, and HTML starters |
| [`packages/api/`](packages/api/) | TypeScript frontend API, declarations and tests |
| [`packages/cli/`](packages/cli/) and [`packages/create-serpens/`](packages/create-serpens/) | npm CLI and project generator |
| [`plugins/updater/`](plugins/updater/) and [`examples/`](examples/) | Updater and example applications |
| [`tests/contracts/`](tests/contracts/) and [`tests/e2e/`](tests/e2e/) | Contract tests and native desktop tests |

## Verify your change

Run these commands from the repository root for the components you change.

```bash
uv run --locked python -m pytest tests/contracts
npm ci --prefix packages/api
npm test --prefix packages/api
npm test --prefix packages/cli
npm test --prefix packages/create-serpens
```

- Test desktop, IPC, and permission changes in both Brownfield and Isolation on the affected platform. Cover accepted and denied requests when changing permissions. Ubuntu acceptance covers Wayland and X11. [Native test commands](docs/release.md#重跑验收)
- For CLI, template, and packaging changes, create a clean project from the local wheel and npm archives. Run `uv sync`, start the app, and build it. [Local distribution checks](docs/release.md#用本地产物验证安装入口)
- Update the relevant documentation and examples when user-facing behavior changes. [Development guide](docs/development.md) · [Plugin guide](docs/plugins.md)
- For each release, add matching entries at the top of the [English changelog](README.en.md#changelog) and [Chinese changelog](README.md#更新日志). Include the version, release date in Beijing time, user-facing changes and any required upgrade steps.

## Open a pull request

Review the staged diff before committing. Include the relevant code, tests, and documentation. Keep credentials, virtual environments, and build outputs in their local directories. Push your branch to your fork and open a pull request against Serpens `main`. Describe the problem, the change, the checks you ran, and the platforms or IPC modes that still need verification. Link the related issue if there is one.
