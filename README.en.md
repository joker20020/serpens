# Serpens

[简体中文](README.md)

<img src="src/serpens/templates/desktop/sdk/serpens.png" alt="Serpens icon" width="88" align="right">

A Python desktop framework for Windows and Ubuntu with native WebViews, Vue and React starters, scoped IPC, and self-contained installers.

## Features

- **System WebViews** use WebView2 on Windows 11 x64 and WebKitGTK on Ubuntu 24.04 x86_64. Ubuntu supports Wayland and X11.
- **Scoped IPC** exposes Python commands and events through Brownfield or Isolation. Capabilities define which windows can invoke each operation and which scopes they can use.
- **Python plugins** extend an application from its uv environment. Selected commands can run in a separate Python worker process.
- **Desktop integration** includes application icons, startup pages, platform directory lookup, and optional minimize-to-tray behavior.
- **Application packaging** bundles a private Python runtime in Windows installers and Ubuntu deb packages. An optional updater supports signed releases from GitHub or a self-hosted HTTPS server.

## Quick start

[Build a text counter from a starter project](docs/quickstart.md) (Chinese). The tutorial walks through adding a Python command, granting the main window access, displaying the result and packaging the app.

Install uv and Python 3.11 or later. Vue and React projects also need Node.js 24 and npm. Windows uses the installed Evergreen WebView2 Runtime or installs it automatically when needed. Ubuntu uses system Python with GI bindings.

Create a Vue project from the npm distribution. Use `react` for the React starter. The generator writes the project files, and `uv sync` creates the Python environment.

```bash
npm create serpens@latest my-app -- --template vue
cd my-app
npm install
cd src-serpens
# On Ubuntu, first run uv venv --python /usr/bin/python3 --system-site-packages
uv sync
cd ..
npm run serpens dev
```

For an HTML and Python project, install the CLI from PyPI and select the `vanilla` starter.

```bash
uv tool install serpens-desktop
serpens init my-app --template vanilla
cd my-app/src-serpens
# On Ubuntu, first run uv venv --python /usr/bin/python3 --system-site-packages
uv sync
uv run --no-sync serpens dev
```

Vue and React keep their Vite starter files in `src/`. The Python app, window configuration, capabilities, and desktop SDK live in `src-serpens/`. Edit `app.py` to register commands and `capabilities.toml` to authorize calls from the frontend. [Application layout and commands](docs/development.md)

## Call Python from TypeScript

The Vue and React starters include `@serpens-app/api` as of 0.3.0. In an existing frontend, run `npm install @serpens-app/api` to use typed commands, events and directory queries.

```ts
import { invoke, isSerpens } from "@serpens-app/api/core";

if (isSerpens()) {
  const reply = await invoke<{ message: string }>("app.ping", {
    scope: "desktop",
    name: "Ada",
  });
  console.log(reply.message); // Hello, Ada!
}
```

Brownfield and Isolation use the same imports and enforce the window's existing capabilities. [Frontend API](packages/api/README.md) · [Project settings](docs/configuration.md)

## Windows and trays

Serpens 0.4.0 adds frameless windows, scoped window controls, custom tray actions and a [separate tray menu WebView](examples/tray-menu/). Version 0.3.0 provides the native Open and Exit menu. The AppKit host and macOS packaging are experimental. [Window controls](docs/windows-and-tray.md) · [Tauri 2 desktop coverage](docs/tauri-parity.md) · [API checklist](docs/tauri-api-index.md)

- [Windows, WebViews, menus and trays](docs/desktop-api.md) · [Targeted events and resources](docs/ipc-resources.md)
- [Desktop plugins and permissions](docs/desktop-plugins.md) · [Vite, icons and installers](docs/developer-tools.md) · [Testing SDK](docs/testing-sdk.md)
- [Linux and macOS packaging](docs/platform-distribution.md) · [Acceptance results and limitations](docs/desktop-acceptance.md)

Current-user uninstallers clean framework caches and preserve personal data. For managed installations, quit the app and pass `--serpens-uninstall-cleanup` to its launcher as the affected user before removing the package.

## Build an application

Run `npm run serpens doctor` to check compiler discovery, then `npm run serpens build` from a Vue or React project root. For the HTML starter, run `uv run --no-sync serpens build` from `src-serpens/`. Windows installers need MSVC x64, the Windows SDK and NSIS. Ubuntu deb builds need `build-essential`, `python3-dev` and `dpkg-deb`.

Cython compiles application modules by default. On Windows and Ubuntu, `npm run serpens -- build --format bundle --python-mode source` creates a directory bundle with Python sources without a C compiler. [Build and installation guide](docs/release.md) · [Upgrade from 0.4.x](docs/release.md#从-04x-升级)

Use the local artifact workflow to test a development build of the framework. [Build wheels and npm archives](docs/release.md#用本地产物验证安装入口)

## Documentation

| Topic | Guide |
| --- | --- |
| Desktop roadmap | [Global shortcuts, notifications, installers and desktop feature coverage](docs/desktop-parity-plan.md) |
| Application development | [Templates, configuration, commands and events](docs/development.md) |
| IPC and capabilities | [Brownfield, Isolation and permissions](docs/ipc-security.md) |
| Desktop paths | [Windows and Ubuntu directory APIs](docs/paths.md) |
| System tray | [Enable minimize-to-tray and check desktop requirements](docs/development.md#最小化到托盘) |
| Plugins and workers | [Extension development](docs/plugins.md) |
| Windows activation (development) | [File associations, custom URL schemes and single-instance window restoration](docs/activation.md) |
| Windows installer (development) | [Languages, license consent, installation scope and silent deployment](docs/windows-installer.md) |
| Notifications (Windows preview) | [Notifications guide](docs/notifications.md) covering category permissions, replacement, cancellation and click activation |
| Global shortcuts (Windows preview) | [Plugin guide](docs/global-shortcut.md) and [tray restore example](examples/global-shortcut/) |
| Application updates | [Signing and serving updates](docs/updater.md) |
| Contributing | [Development environment, tests and pull requests](CONTRIBUTING.en.md) |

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
