**简体中文** · [English](README.en.md)　｜　[快速开始](#快速开始) · [运行演示](#运行-wave-lab) · [文档](#文档) · [更新日志](#更新日志)

[![Serpens · 用 Python 和 Web 技术构建桌面应用。右侧为 Wave Lab 实际运行画面](docs/assets/serpens.png)](examples/wave-lab/)

[![PyPI](https://img.shields.io/pypi/v/serpens-desktop?color=13796b&label=PyPI)](https://pypi.org/project/serpens-desktop/) [![npm](https://img.shields.io/npm/v/create-serpens?color=315cad&label=npm)](https://www.npmjs.com/package/create-serpens) [![Ubuntu desktop acceptance](https://github.com/joker20020/serpens/actions/workflows/ubuntu-acceptance.yml/badge.svg)](https://github.com/joker20020/serpens/actions/workflows/ubuntu-acceptance.yml)

**把你的 Python 脚本做成别人双击就能用的桌面应用。** 用 Vue、React 或原生 HTML 做界面，直接调用本地 Python 函数。Serpens 用系统 WebView 显示页面，把 Python 运行时和项目依赖一起打包。用户无需另装 Python，也无需启动本地 HTTP 服务。

想给数据分析脚本加个交互界面？试试上图的 [Wave Lab](#运行-wave-lab)。想从头做自己的工具？从下面的模板开始。

## 快速开始

准备 [uv](https://docs.astral.sh/uv/getting-started/installation/)、Python 3.11+。Vue 和 React 还需要 Node.js 24 与 npm。开发阶段可以先不装 C 编译器。

<details>
<summary><strong>Ubuntu 24.04</strong> 用户先看这里，Windows 11 可直接开始</summary>

安装系统 WebView 和 Python 绑定。

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-webkit-6.0
```

创建项目后，在首次 `uv sync` 前从项目根目录运行 `uv venv --python /usr/bin/python3 --system-site-packages src-serpens/.venv`。如果已进入 `src-serpens/`，去掉命令末尾的 `src-serpens/.venv`。

</details>

### Vue 或 React

无需克隆框架仓库。创建 Vue 项目可以直接复制以下命令，使用 React 时把第一行最后的 `vue` 换成 `react`。

```bash
npm create serpens@latest my-app -- --template vue
cd my-app
npm install
uv sync --project src-serpens
npm run serpens dev
```

看到桌面窗口里的 Vite 欢迎页就成功了。修改 `src/` 下的组件设计界面，打开 `src-serpens/app.py` 编写 Python 逻辑。`uv sync` 会创建项目环境，请把生成的 `uv.lock` 提交到自己的仓库。

<details>
<summary><strong>只用 Python 和 HTML</strong>，无需安装 Node.js</summary>

```bash
uv tool run --refresh-package serpens-desktop --from serpens-desktop serpens init my-app --template vanilla
cd my-app/src-serpens
uv sync
uv run --no-sync serpens dev
```

页面会显示 **Hello, Serpens!**。在 `brownfield/index.html` 和 `isolation/index.html` 编辑对应模式的页面。[原生 HTML 教程](docs/quickstart.md#原生-html-模板)

</details>

## 让界面调用 Python

Vue 和 React 模板已经带有一条可调用的 Python 命令。在 `src/main.ts` 或 `src/main.tsx` 末尾加上以下代码，在桌面窗口中就能看到 **Hello, Ada!**。

```ts
import { invoke } from "@serpens-app/api/core";

invoke<{ message: string }>("app.ping", { scope: "desktop", name: "Ada" })
  .then(({ message }) => document.body.prepend(message))
  .catch((error) => console.error(error));
```

![主窗口调用 app.ping，宿主检查 app:ping 权限和 desktop 作用域，Python 返回 Hello, Ada!](docs/assets/command.svg)

下面是模板中已有的 Python 函数，在 `src-serpens/app.py` 的 `create_app()` 里可以找到它。

```python
@app.command("app.ping", permission="app:ping", scope="scope",
             params={"scope": str, "name": str})
def ping(*, scope, name):
    return {"message": f"Hello, {name}!"}
```

谁能调用这个函数？`src-serpens/capabilities.toml` 只允许应用自身的 `main` 窗口在 `desktop` 作用域调用它。把前端的 `scope` 改成 `"other"`，控制台就会收到 `PERMISSION_DENIED`。默认的 Brownfield 和可选的 Isolation 使用同一套命令与授权。

**[跟着完整教程做一个文本统计器 →](docs/quickstart.md)** 从这三个文件开始，添加自己的命令、配置权限并打包。

## 运行 Wave Lab

拖动 **Cycles** 滑块或切换 **Tide / Pulse / Echo**。Python 用标准库计算 44 条曲线，WebView 用 Canvas 画出波形。这个示例包含在框架仓库中，只需要 Python、uv 和平台依赖。

```bash
git clone https://github.com/joker20020/serpens.git
cd serpens
uv run --locked python examples/wave-lab/run.py
```

在 Ubuntu 上，请在最后一步前运行 `uv venv --python /usr/bin/python3 --system-site-packages`。[查看 Python 计算](examples/wave-lab/app.py) · [查看渲染代码](examples/wave-lab/wave.js) · [用 Isolation 运行](examples/wave-lab/)

## 从脚本到桌面应用

| 想实现的功能 | 从这里开始 |
| --- | --- |
| 做一个常驻托盘的工具 | [自绘托盘菜单](examples/tray-menu/) · [多窗口与原生菜单](docs/desktop-api.md) · [全局快捷键](examples/global-shortcut/) |
| 在后台处理文件，向界面报告进度 | [应用目录](docs/paths.md) · [Python 工作进程](docs/plugins.md) · [事件与 Channel](docs/ipc-resources.md) |
| 双击文件打开应用，完成后发出通知 | [Windows 文件关联和 URL 协议](docs/activation.md) · [系统通知预览](docs/notifications.md) |
| 向现有用户推送新版本 | [签名更新](docs/updater.md)，支持 GitHub Releases 或自托管 HTTPS 服务 |

### 构建安装包

在 Vue 或 React 项目根目录检查编译器并构建。原生 HTML 项目在 `src-serpens/` 运行 `uv run --no-sync serpens build`。

```bash
npm run serpens doctor
npm run serpens build
```

| 平台 | 系统 WebView | 分发 |
| --- | --- | --- |
| Windows 11 x64 | WebView2，缺少运行时会自动安装 | [Windows 安装器](docs/windows-installer.md)，需要 MSVC x64、Windows SDK 和 NSIS |
| Ubuntu 24.04 x86_64 · Wayland / X11 | GTK 4 + WebKitGTK 6.0 | [deb](docs/platform-distribution.md)，需要 `build-essential`、`python3-dev` 和 `dpkg-deb` |
| macOS · 实验性 | AppKit + WKWebView | [查看已验证范围](docs/desktop-acceptance.md) |

默认用 Cython 编译应用模块。Windows 和 Ubuntu 上想先试运行目录包，可用 `npm run serpens -- build --format bundle --python-mode source`，无需 C 编译器，产物包含应用源码。[构建与分发](docs/release.md) · [从 0.4.x 升级](docs/release.md#从-04x-升级)

## 文档

- **开发应用**　[项目结构与 CLI](docs/development.md#推荐项目结构) · [配置](docs/configuration.md) · [TypeScript API](packages/api/README.md) · [Vite 与图标](docs/developer-tools.md)
- **扩展功能**　[窗口与托盘](docs/windows-and-tray.md) · [安装插件](docs/plugins.md#通过-cli-安装) · [桌面插件](docs/desktop-plugins.md) · [全局快捷键预览](docs/global-shortcut.md)
- **理解框架**　[架构](docs/architecture.md) · [IPC 与权限](docs/ipc-security.md) · [Tauri 2 功能对照](docs/tauri-parity.md) · [API 清单](docs/tauri-api-index.md)
- **测试与维护**　[测试 SDK](docs/testing-sdk.md) · [平台验收](docs/desktop-acceptance.md) · [卸载清理](docs/developer-tools.md#卸载清理) · [开发计划](docs/desktop-parity-plan.md)

## 参与开发

如果 Serpens 帮你把脚本变成了桌面应用，欢迎给项目点一颗 **Star**。遇到问题时，请在 [Issues](https://github.com/joker20020/serpens/issues) 附上操作系统、框架版本和最小复现步骤。想贡献示例、文档或修复，请看[贡献指南](CONTRIBUTING.md)。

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
