# Serpens

<img src="src/serpens/templates/desktop/sdk/serpens.png" alt="Serpens 图标" width="88" align="right">

使用 Web 技术和 Python 构建桌面应用。

[![Ubuntu desktop acceptance](https://github.com/joker20020/serpens/actions/workflows/ubuntu-acceptance.yml/badge.svg)](https://github.com/joker20020/serpens/actions/workflows/ubuntu-acceptance.yml)

Serpens 在系统 WebView 中渲染界面，由 Python 管理原生窗口、IPC、权限和插件。开发者可以保留 Vue 或 React 的默认 Vite 模板，也可以直接使用 HTML 和 JavaScript。

## 特性

- **原生 WebView** 在 Windows 11 x64 上使用 WebView2，在 Ubuntu 24.04 x86_64 上使用 GTK 4 和 WebKitGTK 6.0，覆盖 Wayland 与 X11。
- **有权限边界的 IPC** 通过同一套命令和事件 API 支持 Brownfield 与 Isolation。窗口能力和作用域由应用配置。
- **Python 插件与工作进程** 用 CLI 安装插件并显式配置窗口权限，按需在独立 Python 进程执行命令。
- **应用发行与更新** 从经验证的 uv 环境组装私有 Python 运行时，生成 Windows 安装器或 Ubuntu deb。可选更新插件支持 GitHub Releases 和自托管 HTTPS。

## 快速开始

准备 uv 和目标平台的 WebView。Vue 和 React 还要求 Vite 支持的 Node.js 与 npm。Windows 需设置 `SERPENS_WEBVIEW2_LOADER` 指向 SDK 的 x64 WebView2Loader.dll。Ubuntu 需安装系统 GTK 和 WebKitGTK 绑定。[平台依赖](docs/release.md#构建前准备) · [Vite 入门](https://vite.dev/guide/)

在包发布到注册表后，可从 npm 创建项目。省略 `--template` 使用 Vue，传入 `react` 可选 React。脚手架生成项目文件和 Python 依赖清单，首次执行 `uv sync` 生成 `.venv` 和 `uv.lock`。Ubuntu 用户在首次同步前，先进入 `src-serpens/` 执行 `uv venv --python /usr/bin/python3 --system-site-packages`。

```bash
npm create serpens@latest my-app -- --template vue
cd my-app
npm install
cd src-serpens
uv sync
cd ..
npm run serpens dev
```

从源码试用时，可以用本地 wheel 和两个 npm tarball 执行同样的创建与启动流程。[本地产物验收](docs/release.md#用本地产物验证安装入口)

纯 Python 项目可从 wheel 安装命令行，然后创建带静态 HTML 和 JavaScript 的模板。下面以本地 wheel 为例，执行前将路径替换成实际绝对路径。[Python 安装与模板](docs/development.md#通过-pip-安装)

```text
python -m pip install "/path/to/serpens_desktop-0.1.0-py3-none-any.whl"
serpens init my-app --template vanilla --framework-wheel "/path/to/serpens_desktop-0.1.0-py3-none-any.whl"
cd my-app/src-serpens
uv sync
uv run --no-sync python -m serpens dev
```

Vue 和 React 的前端源码在 `src/`。Python 应用、权限、图标和启动页在 `src-serpens/`。默认启动页在桌面 IPC 握手完成后收起。将生成的 `uv.lock` 纳入版本控制，后续用 `uv sync --locked` 同步。新应用默认使用 Brownfield，也可在项目配置或 CLI 中选择 Isolation。[项目布局与命令](docs/development.md#推荐项目结构)

## 安装插件

同步项目的 uv 环境后，可以从包索引或本地 wheel 安装插件。Vue 或 React 项目从根目录运行 `npm run serpens -- plugin add <包名或路径>`。纯 Python 项目在 `src-serpens/` 中运行 `uv run --no-sync serpens plugin add <包名或路径>`。命令将插件纳入锁定依赖并写入 `serpens.toml`。窗口调用权限由 `capabilities.toml` 授予。[安装与授权](docs/plugins.md#通过-cli-安装)

## 构建应用

从 npm 项目根目录运行 `npm run serpens build`。CLI 构建前端并用已同步的 `src-serpens/.venv` 打包。纯 Python 项目从 `src-serpens/` 运行 `uv run --no-sync python -m serpens build`。Windows 构建需要 NSIS，Ubuntu 构建需要 `dpkg-deb`。[构建与发行](docs/release.md)

## 文档

| 主题 | 内容 |
| --- | --- |
| [应用开发](docs/development.md) | 模板、目录、CLI、命令和事件 |
| [架构设计](docs/architecture.md) | 进程模型、平台适配与发布路径 |
| [IPC 与权限](docs/ipc-security.md) | Brownfield、Isolation 和能力控制 |
| [插件与 worker](docs/plugins.md) | Python 插件和独立工作进程 |
| [自动更新](docs/updater.md) | 签名、发现、下载和安装更新 |
| [发行与验收](docs/release.md) | 构建、安装、升级和平台回归 |

## 参与开发

从仓库根目录运行 `uv sync --locked` 安装开发依赖，并用下列命令运行契约测试。Ubuntu 开发仓库使用与应用相同的系统 Python 环境。原生桌面回归的命令和笔记插件示例分别见发行与开发文档。[桌面验收](docs/release.md#重跑验收) · [笔记插件示例](docs/development.md#笔记插件示例)

```bash
uv run --locked pytest tests/contracts
```
