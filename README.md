# Serpens

Serpens 使用系统 WebView 渲染界面，由 Python 核心管理原生窗口、通信和权限。当前里程碑实现 Windows 11 x64 上的 WebView2 双窗口验收。Ubuntu 24.04 的 Wayland 和 X11、插件加载、工作进程及发行物属于后续阶段。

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

默认使用 Brownfield。在示例目录下添加 `serpens.toml` 可启用 Isolation，实际验收由命令行按模式选择。

```toml
[security.ipc]
mode = "isolation"
```

两种模式共用同一份能力清单。主窗口只能读取 `personal` 集合，设置窗口没有读权限。Isolation 的独立策略可进一步拒绝请求。失去隔离帧或缺少策略文件时，宿主关闭或拒绝开启业务桥。
