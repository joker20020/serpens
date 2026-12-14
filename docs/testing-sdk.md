# 桌面测试 SDK

`serpens.testing` 在应用的 Python 环境中运行真实项目。它调用开发命令使用的应用工厂，加载插件与权限清单，启动系统 WebView，并等待文档握手。默认使用隐藏窗口，不需要浏览器驱动、调试端口或 Selenium。测试代码与 Python 后端具有相同的系统权限，只能加载受信任的项目。

## 从模板开始

先运行一次 `npm run serpens dev` 构建前端资源，随后关闭应用。纯 HTML 模板已有本地页面。在应用根目录创建 `tests/test_ping.py`，以下用例适用于保留默认 `app.ping` 的项目。

```python
from pathlib import Path

import pytest
from serpens.testing import InvokeError, desktop

PROJECT = Path(__file__).resolve().parents[1] / "src-serpens"


@pytest.mark.parametrize("mode", ["brownfield", "isolation"])
def test_ping(mode):
    with desktop(PROJECT, mode=mode) as test:
        test.wait(lambda: test.js("document.readyState === 'complete'"),
                  timeout=10, description="等待前端加载")
        result = test.invoke("app.ping", {"scope": "desktop", "name": "Serpens"})
        assert result == {"message": "Hello, Serpens!"}
        with pytest.raises(InvokeError, match="PERMISSION_DENIED"):
            test.invoke("app.ping", {"scope": "other", "name": "Serpens"})
```

在 `src-serpens` 目录运行以下命令，测试依赖只用于当前运行。

```sh
uv sync
uv run --with pytest python -m pytest ../tests/test_ping.py -q
```

- `desktop(project, mode=None, visible=False)` 接收包含 `serpens.toml` 的目录。省略模式时使用项目配置。每次创建临时 WebView 配置目录，退出时依次关闭浏览器驱动、窗口、插件并删除该目录。应用自己的数据库、系统注册、网络和其他副作用仍然真实存在。请给测试项目使用独立的应用 ID 和测试数据。
- `test.js(expression, window="main")` 执行一条可信的 JavaScript 表达式，自动等待 Promise。结果应可序列化为 JSON，空结果返回 `None`。不要把用户输入拼进表达式。
- `test.invoke(command, params, window="main")` 从指定页面发起 IPC，按 JSON 传参。被拒绝时抛出 `InvokeError`，可断言权限或隔离错误码。插件业务返回的 `{ok: false, ...}` 仍是正常返回值。
- `test.wait(predicate, timeout=5, description="...")` 在等待时处理 UI 事件和后端回包。谓词应快速返回，超时抛出 `TimeoutError`。等待条件的超时不会中断阻塞中的 Python 回调。
- `test.app` 是项目的 Python 应用，`test.host` 可供高级原生诊断。后者的窗口对象、事件轨迹等属于平台实现细节。所有宿主操作都应在主线程和上下文内完成。同一个进程中按顺序运行测试，应用模块名相互冲突或需要并行时使用独立进程。

## 可选的 Windows WebDriver

按 [Microsoft WebView2 测试指南](https://learn.microsoft.com/en-us/microsoft-edge/webview2/how-to/webdriver) 准备与当前 WebView2 Runtime 匹配的 Microsoft Edge WebDriver。版本可通过 `uv run serpens doctor` 的 `engine` 查看。请显式指定可信驱动路径。SDK 不下载驱动，也不修改系统注册表。

在同一个测试文件添加以下用例。

```python
import os


def test_webdriver():
    driver = os.getenv("SERPENS_TEST_EDGEDRIVER")
    if not driver:
        pytest.skip("未指定测试驱动")
    with desktop(PROJECT, webdriver=driver) as test:
        def check(browser):
            return browser.execute_script(
                "return window.serpens.invoke('app.ping', {scope:'desktop', name:'WebDriver'})"
            )
        assert test.drive(check) == {"message": "Hello, WebDriver!"}
```

```powershell
$env:SERPENS_TEST_EDGEDRIVER = 'C:\tools\msedgedriver.exe'
uv run --with pytest --with 'selenium>=4.20,<5' python -m pytest ../tests/test_ping.py -q
```

`SERPENS_TEST_EDGEDRIVER` 是示例测试读取的环境变量。只有传入 `webdriver=` 才启用驱动，已安装的 bundle 和非 Windows 主机会拒绝此选项。启动期间临时设置 WebView2 启动参数，在独立的临时配置中使用系统分配的回环调试端口，读取该配置的活动端口后由 Selenium 附加。若环境已有 WebView2 启动参数或用户目录覆盖，测试拒绝启动并保留原值。调试端口在测试窗口生命周期内可被本机其他进程访问，只应在隔离的开发机或测试机上使用，避免载入敏感数据。

`test.drive(callback)` 在同一个后台线程运行 Selenium 操作，主线程继续处理 UI 和 IPC。回调只操作传入的 Selenium 实例，返回普通断言数据。用 Selenium 显式等待时请设置超时。多窗口项目可以通过 Selenium 的窗口句柄选择目标页面。系统托盘、原生对话框和安装器需要平台原生测试或人工验收。

## 平台验证记录

| 平台 | 原生测试路径 | WebDriver |
| --- | --- | --- |
| Windows 11 x64 | WebView2，Brownfield 和 Isolation 均通过 [SDK 用例](../tests/e2e/test_testing_sdk.py) | WebView2 158.0.4370.61、同版本签名驱动和 Selenium 4.55.0，双模式通过 |
| Ubuntu 24.04 x86_64 | WebKitGTK，通过同一上下文调用，Wayland 与 X11 分别待实机验证 | 暂无 Selenium 适配 |
| macOS | WKWebView，主线程执行，待实机验证 | 暂无 Selenium 适配 |

框架仓库内通过 `uv run --no-sync python -m pytest tests/e2e/test_testing_sdk.py --desktop windows --ipc-mode isolation` 复测。分别选择 `brownfield` 和 `isolation`，可选驱动运行还需提供 Selenium 与上述环境变量。无界面的合约检查见[测试 SDK 合约](../tests/contracts/test_testing_sdk.py)。
