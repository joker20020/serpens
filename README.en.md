[简体中文](README.md) · **English**　｜　[Quick start](#quick-start) · [Run Wave Lab](#run-wave-lab) · [Docs](#documentation) · [Changelog](#changelog)

[![Serpens · Desktop apps with Python and the web. The Wave Lab demo running in WebView2.](docs/assets/serpens.png)](examples/wave-lab/)

[![PyPI](https://img.shields.io/pypi/v/serpens-desktop?color=13796b&label=PyPI)](https://pypi.org/project/serpens-desktop/) [![npm](https://img.shields.io/npm/v/create-serpens?color=315cad&label=npm)](https://www.npmjs.com/package/create-serpens) [![Ubuntu desktop acceptance](https://github.com/joker20020/serpens/actions/workflows/ubuntu-acceptance.yml/badge.svg)](https://github.com/joker20020/serpens/actions/workflows/ubuntu-acceptance.yml)

**Turn a Python script into a desktop app your users can double-click.** Build the UI in Vue, React or plain HTML and call Python functions on the same machine. Serpens renders the UI in the system WebView and bundles a private Python runtime with your dependencies. Your users don’t need to install Python or start a local HTTP server.

Want to see what that looks like? [Run Wave Lab](#run-wave-lab), the app in the banner. To start your own project, pick a template below.

## Quick start

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and Python 3.11+. For Vue or React, add Node.js 24 and npm. You can start developing without a C compiler.

<details>
<summary><strong>Ubuntu 24.04</strong> setup · Windows 11 users can skip this step</summary>

Install the system WebView and Python bindings.

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-webkit-6.0
```

After creating the project, run `uv venv --python /usr/bin/python3 --system-site-packages src-serpens/.venv` from its root before the first `uv sync`. If you are already in `src-serpens/`, omit the final `src-serpens/.venv` argument.

</details>

### Vue or React

Create a project from the published packages. For React, replace `vue` at the end of the first line with `react`.

```bash
npm create serpens@latest my-app -- --template vue
cd my-app
npm install
uv sync --project src-serpens
npm run serpens dev
```

The Vite starter opens in a desktop window. Edit the UI in `src/` and the Python backend in `src-serpens/app.py`. Commit the `uv.lock` file that `uv sync` creates.

<details>
<summary><strong>Python and plain HTML</strong> without Node.js</summary>

```bash
uv tool run --refresh-package serpens-desktop --from serpens-desktop serpens init my-app --template vanilla
cd my-app/src-serpens
uv sync
uv run --no-sync serpens dev
```

The window should display **Hello, Serpens!**. Edit `brownfield/index.html` or `isolation/index.html` for the corresponding IPC mode.

</details>

## Call Python from the UI

The Vue and React starters already include a Python command. Append this code to `src/main.ts` or `src/main.tsx` to display **Hello, Ada!** in the desktop window.

```ts
import { invoke } from "@serpens-app/api/core";

invoke<{ message: string }>("app.ping", { scope: "desktop", name: "Ada" })
  .then(({ message }) => document.body.prepend(message))
  .catch((error) => console.error(error));
```

![The main window calls app.ping. The host checks the app:ping permission and desktop scope before Python returns Hello, Ada!](docs/assets/command.svg)

Here’s the function that handles the call. You’ll find it inside `create_app()` in `src-serpens/app.py`.

```python
@app.command("app.ping", permission="app:ping", scope="scope",
             params={"scope": str, "name": str})
def ping(*, scope, name):
    return {"message": f"Hello, {name}!"}
```

Who gets to call it? The starter’s `src-serpens/capabilities.toml` grants the app’s `main` window access to the `desktop` scope. Change the frontend scope to `"other"` to see `PERMISSION_DENIED` in the console. Both the default Brownfield mode and the optional Isolation mode use the same commands and grants.

**[Build a text counter from the starter →](docs/quickstart.md)** The full tutorial in Chinese walks through adding a command, granting access and building the app.

## Run Wave Lab

Drag the **Cycles** slider or switch between **Tide**, **Pulse** and **Echo**. Python computes 44 curves using just the standard library. The WebView draws them on a canvas. The example ships in this repository and runs without Node.js.

```bash
git clone https://github.com/joker20020/serpens.git
cd serpens
uv run --locked python examples/wave-lab/run.py
```

On Ubuntu, run `uv venv --python /usr/bin/python3 --system-site-packages` before the last command. [Python calculation](examples/wave-lab/app.py) · [Canvas drawing](examples/wave-lab/wave.js) · [Run in Isolation](examples/wave-lab/)

## From script to desktop app

| What you want to build | Where to start |
| --- | --- |
| A utility that lives in the system tray | [Custom tray menu](examples/tray-menu/) · [Windows and menus](docs/desktop-api.md) · [Global shortcut example](examples/global-shortcut/) |
| A file processor with progress updates | [Application paths](docs/paths.md) · [Python workers](docs/plugins.md) · [Events and channels](docs/ipc-resources.md) |
| An app that opens files and reports completion | [Windows file associations and URL schemes](docs/activation.md) · [Notifications preview](docs/notifications.md) |
| A way to update installed apps | [Signed updates](docs/updater.md) from GitHub Releases or your own HTTPS server |

### Build an installer

Run the compiler check and build from your Vue or React project root. With plain HTML, run `uv run --no-sync serpens build` in `src-serpens/`.

```bash
npm run serpens doctor
npm run serpens build
```

| Platform | System WebView | Distribution |
| --- | --- | --- |
| Windows 11 x64 | WebView2, installed automatically if missing | [Windows installer](docs/windows-installer.md) with MSVC x64, the Windows SDK and NSIS |
| Ubuntu 24.04 x86_64 · Wayland / X11 | GTK 4 + WebKitGTK 6.0 | [deb](docs/platform-distribution.md) with `build-essential`, `python3-dev` and `dpkg-deb` |
| macOS · experimental | AppKit + WKWebView | [Tested configurations](docs/desktop-acceptance.md) |

Cython compiles application modules by default. To try a directory bundle on Windows or Ubuntu without a C compiler, run `npm run serpens -- build --format bundle --python-mode source`. This includes your Python source files. [Build guide](docs/release.md) · [Upgrade from 0.4.x](docs/release.md#从-04x-升级)

## Documentation

The TypeScript API and contribution guide are available in English. Most in-depth guides are in Chinese.

- **Develop** · [Project layout and CLI](docs/development.md#推荐项目结构) · [Configuration](docs/configuration.md) · [TypeScript API](packages/api/README.md) · [Vite and icons](docs/developer-tools.md)
- **Extend** · [Windows and trays](docs/windows-and-tray.md) · [Install plugins](docs/plugins.md#通过-cli-安装) · [Desktop plugins](docs/desktop-plugins.md) · [Global shortcuts preview](docs/global-shortcut.md)
- **Understand** · [Architecture](docs/architecture.md) · [IPC and permissions](docs/ipc-security.md) · [Tauri 2 feature comparison](docs/tauri-parity.md) · [API coverage](docs/tauri-api-index.md)
- **Test and maintain** · [Test SDK](docs/testing-sdk.md) · [Platform acceptance](docs/desktop-acceptance.md) · [Uninstall cleanup](docs/developer-tools.md#卸载清理) · [Roadmap](docs/desktop-parity-plan.md)

## Contribute

If Serpens helped you ship a desktop app, consider giving the project a **star**. To [report an issue](https://github.com/joker20020/serpens/issues), include your OS, Serpens version and the shortest steps to reproduce it. For examples, docs and fixes, start with the [contribution guide](CONTRIBUTING.en.md).

## Changelog

Releases appear newest first. Dates use Beijing time (UTC+8). Plugins have their own release versions.

### 0.5.1 · 2026-12-17

- Restored native shadows and rounded corners for resizable frameless windows on Windows 11. The system border no longer covers the top of the WebView at high DPI.
- **Upgrade** — Run `uv add "serpens-desktop==0.5.1"` in your app’s `src-serpens/` directory and rebuild. The fix is in the Python host. You can keep your custom title bar and omit `setShadow(true)`.

### 0.5.0 · 2026-12-17

- All three starters install Cython and setuptools through `uv sync`. Run `serpens doctor` to check compiler detection. Use `--compiler` or `SERPENS_CC` to select a local toolchain.
- Builds compile application modules with Cython by default. Use `--python-mode source` to keep Python sources. The builder filters tests and development dependencies and reports file counts and sizes in the [manifest](docs/release.md#应用代码打包模式).
- The [Windows installer](docs/windows-installer.md#安装目录与升级) adds a top-level application executable and versioned runtime directories. Upgrade the Python updater to 0.1.2 before packaging apps with in-app updates.
- Updated Vue, Vite, build plugins and type definitions. The React starter and frontend packages use TypeScript 7. The Vue starter stays on TypeScript 6 for compatibility with `vue-tsc`.

### Updater 0.1.2 · 2026-12-17

- The Python plugin supports both legacy and versioned Windows directories. The `@serpens-app/plugin-updater` and `@serpens-app/plugin-desktop` packages export `UpdateEvent` with a typed `channel` field.

### 0.4.2 · 2026-12-17

- **Windows taskbar** — Fixed a white strip that covered the taskbar when maximizing a [resizable frameless window](docs/windows-and-tray.md#windows-显示与缩放). The entire window now fits the current monitor’s work area. Explicit fullscreen still uses the entire monitor.
- **Getting started** — The [Quickstart](docs/quickstart.md) includes a working text counter for Vue, React and plain HTML, a permission denial check and a directory build.
- **Upgrade** — Run `uv add "serpens-desktop==0.4.2"` in the app’s `src-serpens/` directory and rebuild. The taskbar fix is in the Python host.

### Updater 0.1.1 · 2026-12-16

- The [updater](docs/updater.md) retries transient failures and resumes interrupted downloads within the same app session. Checks and downloads each have a total time budget. The installer is verified again before launch.
- Status snapshots and events include byte counts, verification stages, failure reasons, HTTP status and retry guidance. TypeScript callers can pass a timeout and an abort signal to `updater.check`. Apps with their own retry logic can set `max_retries = 0`.

### 0.4.1 · 2026-12-15

- **Windows tray** — Fixed blank custom menus on first open and after dismissal. WebView2 visibility now follows its host window.
- **Frameless Windows apps** — Removed the bright strip along the top when resizing is enabled. All four edges and corners remain resizable, and the maximized client area fits the monitor's work area.
- **Upgrade** — Run `uv add "serpens-desktop==0.4.1"` in `src-serpens/` and [rebuild the application](docs/windows-and-tray.md). Both fixes are in the Python host, so updating npm packages alone will leave the old behavior in place.

### 0.4.0 · 2026-12-15

- Added [multiple windows, embedded WebViews, dynamic menus and custom trays](docs/desktop-api.md), plus cross-window events, channels and binary resources.
- Expanded [desktop plugins](docs/desktop-plugins.md) with TypeScript clients for global shortcuts, notifications and updates. Introduced an experimental macOS host.
- Added Vite hot reload, a testing SDK and platform packaging tools. Windows installers gained English and Chinese UI, license acceptance, installation scopes, file associations and URL protocols.

### 0.3.0 · 2026-12-14

- Released [`@serpens-app/api`](packages/api/README.md) with typed commands, events and directory queries. Added configurable application origins and runtime settings.

### 0.2.0 · 2026-12-13

- Added [cross-platform directory queries](docs/paths.md) and minimize-to-tray support. Windows installers gained options to launch the app and create desktop and Start menu shortcuts.

### 0.1.0 · 2026-12-13

- Released the Python framework, npm CLI and project generator with Vue, React and HTML templates. Added native WebViews on Windows and Ubuntu, Brownfield and Isolation messaging, permissions and application packaging.
