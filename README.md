# Serpens

Serpens 使用系统 WebView 渲染界面，由 Python 核心管理原生窗口、通信和权限。Windows 11 x64 使用 WebView2。Ubuntu 24.04 x86_64 使用 GTK 4 和 WebKitGTK 6.0，Wayland 与 X11 由原生验收任务分别验证。

## 文档

| 要完成的工作 | 对应文档 |
| --- | --- |
| 理解进程模型、平台适配和首版设计取舍 | [架构设计](docs/architecture.md) |
| 组织项目目录、创建窗口、编写命令和使用事件 | [应用开发与配置](docs/development.md) |
| 选择 Brownfield 或 Isolation，配置窗口能力和作用域 | [IPC 与权限边界](docs/ipc-security.md) |
| 编写 wheel 插件，启用可选工作进程 | [插件与 worker](docs/plugins.md) |
| 通过 GitHub Releases 或自托管 HTTPS 更新应用 | [自动更新](docs/updater.md) |
| 构建安装包、复跑平台回归、查阅验收结果 | [发行与验收](docs/release.md) |
| 对照阶段 0 至 6 的目标、验收标准和实际进度 | [分阶段实施计划](docs/implementation-plan.md) |

## 开发与诊断

从源码仓库创建默认模板。模板先提供一个启用本地笔记命令的窗口，IPC 默认使用 Brownfield。应用的开发、调试和构建均使用模板目录内的 `.venv`。将应用需要的依赖通过 `uv add` 安装到这个环境后，提交生成的 `uv.lock`。

```powershell
$serpensSource = (Get-Location).Path
uv run --locked python scripts/new-desktop.py ../my-notes
Set-Location ../my-notes
uv venv
uv add --no-editable $serpensSource
uv run --locked python -m serpens dev
```

Windows 启动前需设置下文的 WebView2 Loader 路径。在 Ubuntu 上，先按[构建前准备](docs/release.md)安装 GTK 与 WebKitGTK，再从仓库根目录执行以下命令。

```bash
serpens_source="$PWD"
uv run --locked python scripts/new-desktop.py ../my-notes
cd ../my-notes
uv venv --python /usr/bin/python3 --system-site-packages
uv add --no-editable "$serpens_source"
uv run --locked python -m serpens dev
```

## 笔记插件示例

完成下面的 uv 和 WebView2 准备后，可直接运行笔记示例。`dev` 打开示例的两个原生窗口。`doctor` 显示当前解释器、IPC 模式、WebView2 版本和各窗口的有效授权。示例的 `app.py` 和 `serpens.toml` 展示了应用入口、命令及事件的注册方式。

```powershell
uv sync --locked
uv build --wheel --out-dir .artifacts/wheels examples/plugins/notes
uv pip install --no-deps .artifacts/wheels/serpens_notes-0.1.0-py3-none-any.whl
uv run --locked python -m serpens doctor --project examples/notes
uv run --locked python -m serpens dev --project examples/notes
```

笔记命令由独立 wheel 提供。`serpens.toml` 明确启用发行包，`capabilities.toml` 决定每个窗口能调用什么。插件描述位于 wheel 中，`doctor` 在导入插件前验证描述、依赖和权限声明。原生回归会构建 wheel 并将它装到测试目录。

在 `[plugins.notes]` 中添加 `process_commands = ["notes.read"]`，可让同一个命令使用 wheel 声明的进程入口。应用仍用原来的权限和 `invoke` 调用。每次进程命令独占一个由当前 Python 解释器启动的子进程。崩溃返回 `WORKER_EXITED`，下一次调用可启动新进程。取消、导航和应用退出会终止并回收对应的进程。工作进程以当前用户身份执行，采用与插件相同的信任模型。

应用自己的命令可以用 `App.process_command` 注册，将 `entry` 指向项目内的模块级函数，并传入项目根目录。处理函数只接收已通过权限和作用域校验的 JSON 参数。

异步函数在后台 asyncio 循环执行，同步函数使用有界线程池。前端可向 `invoke` 传入 `{ signal: controller.signal }`。异步处理函数应通过 `finally` 清理资源，同步处理函数可以接收 `CommandContext` 并调用 `check_cancelled()` 协作退出。导航或窗口关闭会撤销其文档会话及资源句柄。

## Windows 验收

使用 uv 创建和同步项目的 `.venv`。安装 Microsoft WebView2 Evergreen Runtime，并从 WebView2 SDK 取出 `build/native/x64/WebView2Loader.dll`。

```powershell
uv sync --locked
$env:SERPENS_WEBVIEW2_LOADER = 'C:\path\to\build\native\x64\WebView2Loader.dll'
uv run --locked pytest tests/contracts
uv run --locked pytest tests/e2e --desktop=windows --ipc-mode=brownfield --acceptance-report=.artifacts/windows-brownfield.jsonl
uv run --locked pytest tests/e2e --desktop=windows --ipc-mode=isolation --acceptance-report=.artifacts/windows-isolation.jsonl
```

验收通过真实 WebView2 执行页面脚本。JSONL 报告逐个追加用例的实际引擎版本、IPC 模式、授权判定、处理函数进入次数所需的记录和消息投递情况。对不匹配的桌面参数，验收入口返回失败并记录未验证。

默认使用 Brownfield。在示例的 `serpens.toml` 中加入以下配置可启用 Isolation，验收时也可通过命令行选择模式。

```toml
[security.ipc]
mode = "isolation"
```

两种模式共用同一份能力清单。主窗口只能读取 `personal` 集合，设置窗口没有读权限。Isolation 的独立策略可进一步拒绝请求。失去隔离帧或缺少策略文件时，宿主关闭或拒绝开启业务桥。

## 构建发行包

在目标平台用 uv 准备并调试项目，构建器从该环境收集基础 CPython、标准库和已安装的第三方包。Windows 需要 WebView2 Loader 和 NSIS。Ubuntu 使用系统 Python 3.12 创建 uv 环境，并从发行版安装 `python3-gi`、`gir1.2-gtk-4.0`、`gir1.2-webkit-6.0` 和 `dpkg-deb`。

```powershell
$env:SERPENS_MAKENSIS = 'C:\path\to\makensis.exe'
uv run --locked python -m serpens build --project examples/notes --mode brownfield --format installer
uv run --locked python -m serpens build --project examples/notes --mode isolation --format installer
```

```bash
uv venv --python /usr/bin/python3 --system-site-packages
uv sync --locked --python /usr/bin/python3
uv build --wheel --out-dir .artifacts/wheels examples/plugins/notes
uv pip install --no-deps .artifacts/wheels/serpens_notes-0.1.0-py3-none-any.whl
uv run --locked python -m serpens build --project examples/notes --mode brownfield --format deb
uv run --locked python -m serpens build --project examples/notes --mode isolation --format deb
```

每份发行物带有 SHA256 文件清单并使用包内 Python。开发目录、用户缓存和应用数据不进入发行物。Windows 安装后可通过开始菜单启动。Ubuntu 安装后提供桌面入口和 `/usr/bin/serpens-notes`。

如果 Ubuntu 上的 WebKitGTK 在启动时报告 `bwrap: setting up uid map: Permission denied`，可安装发行版的 `apparmor-profiles` 包并加载 Bubblewrap 专用配置 `sudo apparmor_parser -r /usr/share/apparmor/extra-profiles/bwrap-userns-restrict`。该配置只作用于 Bubblewrap。

验证笔记示例的发行包时，在构建环境安装 NumPy，并启用 `process_commands = ["notes.read"]`。Windows 的 `scripts/verify-windows-install.ps1` 可验收指定安装器，并可附带一个更高版本验证升级。Ubuntu 的 GitHub Actions 在独立的 Wayland 和 X11 会话中安装同一份 deb，用隔离网络命名空间运行随包的验收入口。
