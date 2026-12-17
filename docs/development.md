# 应用开发

开发版支持 [Vite HMR、调试工具和图标命令](developer-tools.md)、[应用测试 SDK](testing-sdk.md)及[桌面插件](desktop-plugins.md)。

Serpens 提供 Vue、React 和静态 HTML 模板。脚手架生成项目文件和 `src-serpens/pyproject.toml`。开发者在 `src-serpens/` 显式执行 `uv sync`，生成 `uv.lock` 和 `.venv`。开发、诊断与构建使用该环境。

0.5.0 的三个模板均已配置 `[build.python]` 下的 `mode = "cython"`，`uv sync` 会同时安装 dev 组中的 Cython 和 setuptools。系统 C 编译器由开发机提供。运行 `uv run --no-sync serpens doctor` 查看探测结果，必要时用 `--compiler` 或 `SERPENS_CC` [指定编译器位置](release.md#检查和选择编译器)。本地开发版请使用[同批次构建的 wheel 和 npm 包](release.md#用本地产物验证安装入口)创建应用。

从 npm 或 PyPI 安装成品后，可按 Quickstart 创建项目、编辑前后端并构建桌面安装包。[使用分发版开发应用](quickstart.md)

## 开发版的一次性事件

使用 `@serpens-app/api/event` 的 `once` 可在收到第一条匹配事件后自动取消订阅。过滤条件与 `listen` 相同，仍需注册主题并授予订阅权限。以下示例适用于已启用 notes 插件的应用。

```ts
import { once } from "@serpens-app/api/event";

const cancel = await once<{ collection: string }>(
  "notes.changed", { collection: "personal" },
  ({ collection }) => console.log(collection),
);
```

组件提前卸载时调用 `await cancel()`。处理函数尚未返回时，后续事件也不会重复触发它。发送到其他窗口请使用[定向事件](ipc-resources.md)。详见[事件对照](tauri-parity.md#3-事件ipc-与生命周期)。

## macOS 实验宿主

使用 0.5.1 的[本地 wheel 和 npm 包](release.md#用本地产物验证安装入口)，在图形桌面会话中开发。用 `uv sync --python 3.12` 安装 PyObjC 与 WebKit 绑定。已有应用还需检查插件声明和授权平台列表中的 `macos`。开发入口使用 AppKit 和系统 WKWebView。应用包、DMG、签名与公证的要求见[平台分发](platform-distribution.md)。

在框架源码目录可用以下命令复现[原生回归](../tests/macos/test_host.py)。

```bash
uv sync --locked --python 3.12
.venv/bin/python -m pytest tests/macos -vv
```

## 选择模板

| 参数 | 前端 | 开发入口 |
| --- | --- | --- |
| `vue` | Vite 官方 Vue + TypeScript 默认模板，省略参数时使用 | `npm run serpens dev` |
| `react` | Vite 官方 React + TypeScript 默认模板 | `npm run serpens dev` |
| `vanilla` | 随 Serpens 提供的本地 HTML 和 JavaScript | 在 `src-serpens/` 运行 `uv run --no-sync python -m serpens dev` |

Vue 和 React 保留默认模板的页面、样式和组件。桌面 CLI 在启动或构建时调用 Vite 的构建脚本，将静态产物放入对应 IPC 模式目录，再接入 Serpens SDK 和默认启动页。桌面开发窗口加载这些本地资源。浏览器前端开发可使用模板自带的 `npm run dev`。[Vite 模板](https://vite.dev/guide/#scaffolding-your-first-vite-project)

## 通过 npm 创建

下列命令从公共注册表安装最新版本。Ubuntu 用户先在 `src-serpens/` 执行 `uv venv --python /usr/bin/python3 --system-site-packages`，再执行首次 `uv sync`。如需验证源码修改，请用同一批本地产物完成以下流程。[本地产物验收](release.md#用本地产物验证安装入口)

```bash
npm create serpens@latest my-app -- --template react
cd my-app
npm install
cd src-serpens
uv sync
cd ..
npm run serpens dev
```

生成器根据新目录的名称派生应用 ID，并为 Vue 或 React 添加 `@serpens-app/cli` 开发依赖。已有前端项目可从根目录安装 CLI 并执行如下命令。初始化生成 `src-serpens/`，保留原前端文件。项目的 `npm run build` 应生成 `dist/index.html` 及其静态资源。

```bash
npm install -D @serpens-app/cli
npx serpens init
cd src-serpens
uv sync
cd ..
npx serpens dev
```

## 通过 pip 安装

Python 发行包名为 `serpens-desktop`，代码仍通过 `import serpens` 导入框架。使用公开发行版时用 `python -m pip install serpens-desktop` 安装。使用本地 wheel 时，在有 pip 的 Python 环境中执行下列命令，并替换 wheel 路径。用于执行脚手架的环境与生成应用的 uv 项目环境各自独立。

```text
python -m pip install "/path/to/serpens_desktop-0.5.1-py3-none-any.whl"
serpens init my-app --template vanilla --framework-wheel "/path/to/serpens_desktop-0.5.1-py3-none-any.whl"
cd my-app/src-serpens
uv sync
uv run --no-sync python -m serpens dev
```

在 Ubuntu，首次同步前先用 `uv venv --python /usr/bin/python3 --system-site-packages` 准备能访问系统 GI 绑定的项目环境。通过 pip 生成 Vue 或 React 时，同步 Python 环境后回到生成项目根目录，安装 npm 依赖并运行 `npm run serpens dev`。[构建前准备](release.md#构建前准备)

## 推荐项目结构

Vue 与 React 把 Vite 前端放在仓库根目录，Python 后端和桌面配置放在 `src-serpens/`。静态模板也以 `src-serpens/` 为 Python 项目目录，直接提供两种模式的 HTML 入口。目录分工参考 Tauri 的后端子目录与 Electron 的主进程和渲染进程模型。[Tauri 项目结构](https://v2.tauri.app/start/project-structure/) · [Electron 进程模型](https://www.electronjs.org/docs/latest/tutorial/process-model)

```text
my-app/
├── package.json                  # Vue、React 的前端依赖和构建命令
├── package-lock.json             # npm install 后生成
├── vite.config.ts
├── index.html
├── src/                          # Vue 或 React 原始前端源码
├── public/                       # 前端静态资源
├── src-serpens/
│   ├── app.py                    # Python 工厂入口 app:create_app
│   ├── pyproject.toml            # Python 依赖
│   ├── uv.lock                   # 首次运行 uv sync 后生成
│   ├── .venv/                    # 本地 uv 应用环境
│   ├── serpens.toml              # 应用、窗口、IPC 和插件配置
│   ├── capabilities.toml         # 窗口权限和作用域
│   ├── icons/serpens.ico         # Windows 多尺寸应用图标
│   ├── sdk/                      # IPC 桥接代码、启动页与 PNG 图标
│   ├── frame/                    # Isolation 帧和策略
│   ├── brownfield/               # Brownfield 运行资源
│   └── isolation/                # Isolation 运行资源
└── .artifacts/dist/              # npm CLI 默认打包输出
```

提交项目的依赖清单和锁文件。后续用 `uv sync --locked` 同步，并在各开发机通过 uv 重建本地 `.venv`。应用增大时，可在 `src-serpens/` 下增加 `commands/`、`services/` 和 `tests/`。启用更新插件时，将 `updater.toml` 放在 `src-serpens/`。[自动更新配置](updater.md)

## 项目环境与入口

窗口尺寸、应用与隔离页来源、IPC 超时、队列容量、安装包元数据及输出目录的完整说明见[项目配置](configuration.md)。

npm CLI 直接运行已经同步好的 `src-serpens/.venv` 解释器，并要求项目已有 `uv.lock`。Python CLI 从 `--project` 向上查找最近的 `pyproject.toml`，选用该目录下的 `.venv`。用 `uv add` 声明依赖，用 `uv sync --locked` 复原已锁定的环境。IDE 调试时选择 Windows 的 `src-serpens/.venv/Scripts/python.exe` 或 Ubuntu、macOS 的 `src-serpens/.venv/bin/python`，模块填 `serpens`，参数填 `dev`，工作目录选 `src-serpens/`。

| 配置项 | 用途 |
| --- | --- |
| `app.id`、`app.version` | 安装包标识和三段数字版本。升级保留同一 ID |
| `app.entry` | 创建 `App` 的零参数工厂，格式为 `module:function` |
| `app.windows` | 唯一的窗口标签列表，用于创建窗口、匹配能力 |
| `app.title` | 可选的初始原生窗口标题，也用于安装程序或桌面入口的显示名称 |
| `app.minimize_to_tray` | 默认为 `false`。启用后，第一个配置窗口可以最小化到系统托盘 |
| `app.decorations`、`app.tray` | 开发版的原生装饰开关、菜单文字与独立托盘窗口，见[窗口配置](windows-and-tray.md) |
| `app.icon.windows`、`app.icon.linux` | 可选的应用图标。Windows 使用 ICO，Linux 使用 PNG，路径相对于 `serpens.toml` 所在目录 |
| `app.verify` | 可选自检函数，接收已启动的宿主，返回可序列化的检查结果 |
| `security.capabilities` | 相对于 Python 项目目录的权限文件，默认 `capabilities.toml` |
| `security.ipc.mode`、`security.ipc.isolation_dir` | 默认 `brownfield`，隔离策略目录默认 `frame` |
| `plugins.<id>` | 选择发行包、启用插件及进程命令，见[插件开发](plugins.md) |

从前端根目录运行 `npm run serpens doctor`，或进入 `src-serpens/` 运行 `uv run --no-sync python -m serpens doctor`，可以核对解释器、桌面后端、模式、有效授权与未收集的依赖来源。用 `npm run serpens -- dev --mode isolation` 覆盖本次桌面启动的 IPC 模式。

### 窗口标题与应用图标

新项目以目录名作为原生窗口标题，随模板提供 `icons/serpens.ico` 和 `sdk/serpens.png`。替换项目资源并更新 `serpens.toml` 可使用自有图标。Linux 的启动页和原生应用图标默认引用同一份 PNG 文件。

```toml
[app]
title = "我的应用"

[app.icon]
windows = "icons/app.ico"
linux = "icons/app.png"
```

将图标资源和项目一同提交。Windows 使用 ICO 作为原生窗口、开始菜单快捷方式、已安装应用列表和安装器图标。Ubuntu 桌面启动器和 X11 窗口使用 PNG。Wayland 的任务栏或 Dock 根据已安装的桌面入口显示图标。运行期间可通过 `context.window.set_title(text)` 修改当前窗口的标题。

### 默认启动页

`src-serpens/sdk/startup.html` 定义启动页内容，`startup.css` 定义样式。Vue 和 React 模板由 npm CLI 将启动页插入桌面构建的 HTML。纯 HTML 模板在初始化时把这段内容写入 `brownfield/index.html` 和 `isolation/index.html`，后续可直接编辑这两个页面。浏览器运行 Vite 时看到原有前端页面。

启动页在当前文档的 IPC 握手收到 `ready` 后自动收起。这个步骤使用 SDK 的连接状态，无需额外命令权限。页面使用本地 SDK 资源，两种 IPC 模式的窗口授权规则适用。若自定义启动页结构，也要更新 `app.py` 中的 `verify_roundtrip`。

### 最小化到托盘

在 `src-serpens/serpens.toml` 的现有 `[app]` 表中加入以下配置，启用第一个窗口的托盘行为。

```toml
[app]
minimize_to_tray = true
```

Windows 使用系统窗口的最小化按钮。Ubuntu 的 Wayland 与 X11 使用 Serpens 提供的标题栏最小化按钮。Ubuntu 需要桌面提供兼容 StatusNotifierItem 的托盘，菜单由支持 DBusMenu 的桌面显示，例如启用了 AppIndicator 扩展的 GNOME 或 KDE Plasma。托盘不可用时，窗口正常最小化。

托盘菜单的 **Open** 恢复原窗口和 WebView 会话，**Exit** 使用应用的正常退出流程。窗口关闭按钮仍关闭窗口。配置在 Brownfield 和 Isolation 中均生效，无需添加 IPC 权限。

开发版可配置 `app.decorations = false` 隐藏系统标题栏，并注册 Python 托盘菜单或使用独立的 WebView 菜单。详见[窗口控制与权限](windows-and-tray.md)和[完整示例](../examples/tray-menu/)。

## 从页面调用命令

默认生成的 Python 工厂注册 `app.ping`，能力文件授予 `main` 窗口调用 `desktop` 作用域的权限。在桌面窗口的页面中调用如下方法，可收到 Python 返回的问候信息。[模板工厂](../src/serpens/templates/desktop/app.py)

Vue 和 React 模板使用 `@serpens-app/api`，在桌面环境中可直接导入。下例可放在前端入口模块的顶层。

```ts
import { invoke } from "@serpens-app/api/core";

const result = await invoke<{ message: string }>("app.ping", {
  scope: "desktop",
  name: "Serpens",
});
console.log(result.message); // Hello, Serpens!
```

纯 HTML 模板可直接使用 `window.serpens.invoke` 和 `window.serpens.listen`。TypeScript 可从 `@serpens-app/api/event` 导入 `listen`，使用 `const stop = await listen(topic, filter, handler)` 订阅，再用 `await stop()` 取消订阅。完整示例见[前端 API](../packages/api/README.md)。

两种 IPC 模式共用这一接口。页面可以并发等待命令，传入 `{ signal: controller.signal }` 可以取消等待。事件订阅使用 `window.serpens.listen`，还需要独立的事件权限。[IPC 与权限](ipc-security.md) · [桥实现示例](../examples/notes/sdk/bridge.js)

Python 可用 `AppPaths` 查询应用数据、配置、缓存和个人目录。前端可经 `window.serpens.path` 或 `invoke()` 查询已获授权的目录。[跨平台应用目录](paths.md)

## 后台任务和资源

协程在后台 asyncio 循环工作，同步函数进入线程池。长时间同步命令可在注册时指定 `with_context=True`，接收关键字参数 `context`，在工作单元之间调用 `context.check_cancelled()`。协程用 `finally` 释放资源。进程命令适合需要强制中止或隔离原生库崩溃的工作。

`context.window.set_title(text)` 和 `context.app.emit(topic, payload)` 把操作交给 UI 线程并返回 Future。通过 `context.resources.add(rows)` 可以把数据保存在当前文档的资源表中，将句柄返回页面，再由已授权的命令调用 `page(handle, offset, size)`、`release(handle)`。每个文档最多持有 64 个资源，每页最多 256 项。重载或关闭窗口会撤销旧句柄，并丢弃迟到的命令结果。[运行时用例](../tests/e2e/test_runtime.py)

## 笔记插件示例

仓库中的笔记应用用于观察多窗口权限、事件、插件加载及 worker 的行为。按目标平台完成环境准备，从 Serpens 仓库根目录运行下列命令。

```text
uv sync --locked
uv build --wheel --out-dir .artifacts/wheels examples/plugins/notes
uv pip install --no-deps .artifacts/wheels/serpens_notes-0.1.0-py3-none-any.whl
uv run --locked python -m serpens doctor --project examples/notes
uv run --locked python -m serpens dev --project examples/notes
```

示例配置明确启用独立 wheel，能力文件决定各窗口能读取的笔记集合。在 `[plugins.notes]` 中加入 `process_commands = ["notes.read"]` 后，同一命令使用 wheel 声明的进程入口。工作进程崩溃时返回 `WORKER_EXITED`，后续调用可以启动新进程。取消、导航和应用退出都会回收对应进程。[笔记应用配置](../examples/notes/serpens.toml) · [插件开发](plugins.md)
