# Serpens

[English](README.en.md)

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

[跟着 Quickstart 做一个文本统计器](docs/quickstart.md)。从分发版模板开始，添加 Python 命令，给主窗口授权，在界面上查看统计结果，最后打包应用。

准备好 uv、Node.js 24 和平台依赖后，运行以下命令启动 Vue 模板。将 `vue` 改为 `react` 可使用 React。也可以从 PyPI 创建[原生 HTML 应用](docs/quickstart.md#原生-html-模板)。

Ubuntu 用户在 `src-serpens/` 首次执行 `uv sync` 前，先运行 `uv venv --python /usr/bin/python3 --system-site-packages`。

```bash
npm create serpens@latest my-app -- --template vue
cd my-app
npm install
cd src-serpens
uv sync
cd ..
npm run serpens dev
```

Vue 和 React 的前端源码在 `src/`。Python 应用、权限、图标和启动页在 `src-serpens/`。默认启动页在桌面 IPC 握手完成后收起。将生成的 `uv.lock` 纳入版本控制，后续用 `uv sync --locked` 同步。新应用默认使用 Brownfield，也可在项目配置或 CLI 中选择 Isolation。[项目布局与命令](docs/development.md#推荐项目结构)

## 从 TypeScript 调用 Python

0.3.0 起，Vue 和 React 模板自带 `@serpens-app/api`。已有项目在前端根目录运行 `npm install @serpens-app/api`，即可使用带类型声明的命令、事件和目录接口。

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

两种 IPC 模式共用相同的导入方式和窗口授权。[前端 API](packages/api/README.md) · [项目配置](docs/configuration.md)

## 窗口和托盘

Serpens 0.4.0 增加了自绘标题栏、按动作授权的窗口控制和[自定义托盘菜单示例](examples/tray-menu/)。0.3.0 可使用原生托盘菜单。macOS 宿主和打包仍在实验阶段。参阅[窗口和托盘](docs/windows-and-tray.md)及 [Tauri 2 桌面功能逐项对照](docs/tauri-parity.md)和[前端 API 清单](docs/tauri-api-index.md)。

- [动态窗口、WebView、菜单与托盘](docs/desktop-api.md) · [跨窗口事件、Channel 与图像资源](docs/ipc-resources.md)
- [桌面插件及权限](docs/desktop-plugins.md) · [Vite 开发、图标和打包](docs/developer-tools.md) · [自动化测试 SDK](docs/testing-sdk.md)
- [卸载清理](docs/developer-tools.md#卸载清理) · [Linux 与 macOS 分发](docs/platform-distribution.md) · [各平台验收状态](docs/desktop-acceptance.md)

## 安装插件

同步项目的 uv 环境后，可以从包索引或本地 wheel 安装插件。Vue 或 React 项目从根目录运行 `npm run serpens -- plugin add <包名或路径>`。纯 Python 项目在 `src-serpens/` 中运行 `uv run --no-sync serpens plugin add <包名或路径>`。命令将插件纳入锁定依赖并写入 `serpens.toml`。窗口调用权限由 `capabilities.toml` 授予。[安装与授权](docs/plugins.md#通过-cli-安装)

## 构建应用

在前端根目录运行 `npm run serpens doctor` 检查 C 编译器，再运行 `npm run serpens build`。纯 Python 项目从 `src-serpens/` 运行 `uv run --no-sync serpens build`。Windows 安装包需要 MSVC x64、Windows SDK 和 NSIS，Ubuntu deb 需要 `build-essential`、`python3-dev` 和 `dpkg-deb`。

默认用 Cython 编译应用模块。Windows 和 Ubuntu 暂无编译器时可运行 `npm run serpens -- build --format bundle --python-mode source` 生成含源码的目录包。[构建与发行](docs/release.md) · [从 0.4.x 升级](docs/release.md#从-04x-升级)

## 文档

| 主题 | 内容 |
| --- | --- |
| [分发版 Quickstart](docs/quickstart.md) | 安装已发布的包、创建项目、开发和打包 |
| [应用开发](docs/development.md) | 模板、目录、CLI、命令和事件 |
| [桌面能力补齐计划](docs/desktop-parity-plan.md) | 全局快捷键、通知、安装器及其余桌面能力的实施顺序和验收标准 |
| [架构设计](docs/architecture.md) | 进程模型、平台适配与发布路径 |
| [IPC 与权限](docs/ipc-security.md) | Brownfield、Isolation 和能力控制 |
| [跨平台应用目录](docs/paths.md) | Python 目录查询、前端 Path API 和按目录授权 |
| [插件与 worker](docs/plugins.md) | Python 插件和独立工作进程 |
| [系统通知](docs/notifications.md) | Windows 安装版预览，支持按类别授权、替换、撤回和点击恢复 |
| [全局快捷键](docs/global-shortcut.md) | Windows 开发预览，含[恢复托盘窗口示例](examples/global-shortcut/) |
| [自动更新](docs/updater.md) | 签名、发现、下载和安装更新 |
| [文件与链接激活](docs/activation.md) | Windows 文件关联、自定义 URL 协议和单实例窗口恢复 |
| [Windows 安装器](docs/windows-installer.md) | 中英双语、许可确认、安装范围和静默部署 |
| [构建与验收](docs/release.md) | 构建分发产物、安装应用和运行平台回归 |

## 参与开发

欢迎提交问题、修复、功能和文档改进。贡献指南包含开发环境、源码目录、验证命令和 Pull Request 流程。[贡献指南](CONTRIBUTING.md) · [Contributing in English](CONTRIBUTING.en.md)

## 更新日志

按版本从新到旧排列，日期采用北京时间。插件独立发布，版本号可能与框架不同。

### 0.5.1 · 2026-12-17

- 修复 Windows 11 上[可缩放的无边框窗口](docs/windows-and-tray.md#windows-显示与缩放)缺少系统阴影和圆角的问题，避免高 DPI 下额外的描边覆盖网页顶部。
- **升级**　在已有应用的 `src-serpens/` 中运行 `uv add "serpens-desktop==0.5.1"` 并重新构建。修复位于 Python 宿主，无需修改自绘标题栏或额外调用 `setShadow(true)`。

### 0.5.0 · 2026-12-17

- 三种模板通过 `uv sync` 准备 Cython 和 setuptools。`serpens doctor` 显示编译器探测结果，支持用 `--compiler` 或 `SERPENS_CC` [指定编译器](docs/release.md#检查和选择编译器)。
- 构建默认用 Cython 将应用 Python 模块编译为原生扩展，可用 `--python-mode source` 保留源码。新增测试文件和开发依赖过滤及按目录统计的[构建清单](docs/release.md#应用代码打包模式)。
- [Windows 安装器](docs/windows-installer.md#安装目录与升级)在根目录提供应用 EXE，按版本管理运行文件。启用应用内更新时请先升级 Python 插件到 0.1.2。
- 更新 Vue、Vite、前端构建插件和类型定义。React 模板及前端包使用 TypeScript 7，Vue 模板保留兼容 `vue-tsc` 的 TypeScript 6。

### 更新插件 0.1.2 · 2026-12-17

- Python 插件兼容旧版和 0.5.0 的 Windows 安装目录。npm 包 `@serpens-app/plugin-updater` 与 `@serpens-app/plugin-desktop` 导出 `UpdateEvent`，订阅回调可直接读取 `channel`。

### 0.4.2 · 2026-12-17

- **Windows 任务栏**　修复[可调整大小的无边框窗口](docs/windows-and-tray.md#windows-显示与缩放)最大化时遮住任务栏、屏幕底部出现白条的问题。普通最大化将整个窗口限制在当前显示器的工作区，显式全屏仍可覆盖整个显示器。
- **入门教程**　[Quickstart](docs/quickstart.md) 现在提供 Vue、React 和原生 HTML 的完整文本统计示例，涵盖权限拒绝测试和目录打包。
- **升级**　在已有应用的 `src-serpens/` 中运行 `uv add "serpens-desktop==0.4.2"` 并重新构建。任务栏修复位于 Python 宿主。

### 更新插件 0.1.1 · 2026-12-16

- [自动更新](docs/updater.md)支持限次重试和同一应用会话内的断点续传。检查和下载分别使用总时限，安装前仍会核对完整文件。
- 状态和事件提供字节进度、校验阶段、故障原因、HTTP 状态及重试提示。TypeScript 的 `updater.check` 支持超时和取消。已有应用自行重试时可设 `max_retries = 0`。

### 0.4.1 · 2026-12-15

- **Windows 托盘**　修复自定义菜单首次打开或收起后再次打开时出现白屏的问题。WebView2 会跟随宿主窗口显示和隐藏。
- **Windows 无边框窗口**　修复启用缩放后顶部出现亮条的问题。保留四边和四角的缩放操作，最大化时将客户区限制在显示器工作区。
- **升级**　已有项目在 `src-serpens/` 执行 `uv add "serpens-desktop==0.4.1"` 后[重新构建应用](docs/windows-and-tray.md)。修复位于 Python 宿主，单独更新 npm 包无法生效。

### 0.4.0 · 2026-12-15

- 新增[多窗口、嵌入式 WebView、动态菜单和自定义托盘](docs/desktop-api.md)，支持跨窗口事件、Channel 和二进制资源。
- 扩展[桌面插件](docs/desktop-plugins.md)，提供全局快捷键、系统通知和更新器的 TypeScript 客户端。新增实验性 macOS 宿主。
- 新增 Vite 热更新、测试 SDK 和多平台打包工具。Windows 安装器支持中英文、许可确认、安装范围、文件关联和 URL 协议。

### 0.3.0 · 2026-12-14

- 发布 [`@serpens-app/api`](packages/api/README.md)，为命令、事件和目录查询提供 TypeScript 接口。支持配置应用来源和运行时参数。

### 0.2.0 · 2026-12-13

- 新增[跨平台目录查询](docs/paths.md)和最小化到托盘。Windows 安装器增加启动应用、创建桌面快捷方式和开始菜单入口选项。

### 0.1.0 · 2026-12-13

- 首次发布 Python 框架、npm CLI 和脚手架，支持 Vue、React 和 HTML 模板。提供 Windows 与 Ubuntu 系统 WebView、Brownfield 与 Isolation 通信、权限控制及应用打包。
