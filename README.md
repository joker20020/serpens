# Serpens

Serpens 使用系统 WebView 渲染界面，由 Python 核心管理原生窗口、通信和权限。当前里程碑实现 Windows 11 x64 上的 WebView2 双窗口验收。Ubuntu 24.04 的 Wayland 和 X11、插件加载、工作进程及发行物属于后续阶段。

## 开发与诊断

完成下面的 uv 和 WebView2 准备后，可直接运行笔记示例。`dev` 打开示例的两个原生窗口。`doctor` 显示当前解释器、IPC 模式、WebView2 版本和各窗口的有效授权。示例的 `app.py` 和 `serpens.toml` 展示了应用入口、命令及事件的注册方式。

```powershell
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
