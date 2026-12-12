# 应用开发

从仓库根目录按 [README](../README.md) 创建项目。生成器要求目标目录尚未存在，目录名使用小写字母、数字和连字符，并以字母开头。模板创建一个 `main` 窗口和本地笔记命令。需要学习插件或多窗口授权时，运行仓库中的 [notes 示例](../examples/notes/serpens.toml)。

## 推荐项目结构

```text
my-notes/
├── pyproject.toml       # 项目元数据和 Python 依赖
├── uv.lock              # 依赖锁文件，运行 uv add 或 uv sync 后生成
├── .venv/               # uv 管理的开发、调试和构建环境
├── .gitignore
├── app.py               # Python 应用入口，默认 app:create_app
├── serpens.toml         # 应用、窗口、IPC 和插件配置
├── capabilities.toml    # 窗口权限和作用域
├── brownfield/
│   └── index.html       # 默认模式的页面入口
├── isolation/
│   └── index.html       # Isolation 模式的页面入口
├── frame/
│   ├── index.html       # 独立隔离帧
│   └── frame.js         # 隔离引导、策略和认证封装
├── sdk/
│   ├── bridge.js        # 两种模式共用的前端 IPC SDK
│   └── notes.js         # 笔记示例的页面逻辑
└── notes.json           # 笔记示例数据
```

提交 `pyproject.toml` 和 `uv.lock`，在各目标平台用 uv 创建本地 `.venv`。Python 业务增多时可将模块组织到项目根目录下的包里，例如在 `my_notes/application.py` 定义工厂，并将 `app.entry` 更新为 `my_notes.application:create_app`。

使用前端构建工具时，让对应模式的静态产物保留模板中的 `index.html` 入口和 SDK 引用。仅发布默认 Brownfield 模式时，运行所需的页面入口是 `brownfield/index.html`。同时发布 Isolation 时，保留 `isolation/index.html` 与独立的 `frame/` 资源。启用更新插件时，在项目根目录添加 `updater.toml`。[自动更新配置](updater.md)

## 项目环境与入口

CLI 从 `--project` 向上查找最近的 `pyproject.toml`，选用该目录下的 `.venv`。从其他 Python 启动 CLI 时，它会重新进入项目解释器。用 `uv add` 声明依赖，用 `uv sync --locked` 复原已锁定的环境。Ubuntu 24.04 使用发行版 Python 3.12 和可见系统 GI 绑定的虚拟环境。IDE 调试时选择 Windows 的 `.venv/Scripts/python.exe` 或 Ubuntu 的 `.venv/bin/python`，模块填 `serpens`，参数填 `dev`，工作目录选模板项目根目录。

| 配置项 | 用途 |
| --- | --- |
| `app.id`、`app.version` | 安装包标识和三段数字版本。升级保留同一 ID |
| `app.entry` | 创建 `App` 的零参数工厂，格式为 `module:function` |
| `app.windows` | 唯一的窗口标签列表，用于创建窗口、匹配能力 |
| `app.verify` | 可选发行自检函数，接收已启动的宿主，返回可序列化的检查结果 |
| `security.capabilities` | 相对于项目根目录的权限文件，默认 `capabilities.toml` |
| `security.ipc.mode`、`security.ipc.isolation_dir` | 默认 `brownfield`，隔离策略目录默认 `frame` |
| `plugins.<id>` | 选择发行包、启用插件及进程命令，见[插件开发](plugins.md) |

开发宿主使用本地资源。启动 `dev` 前运行 `uv run --locked python -m serpens doctor` 可以核对解释器、实际桌面后端、模式、有效授权与未收集的依赖来源。用 `--mode isolation` 可覆盖本次命令的配置。

## 从页面调用命令

在应用工厂里注册命令。下面的处理函数用经过校验的集合作为查找键，只有命中相应集合的记录才会返回。可运行的完整版本见[模板工厂](../templates/desktop/app.py)。

```python
@app.command("notes.read", permission="notes:read", scope="collection",
             params={"collection": str, "id": str})
def read_note(*, collection, id):
    return catalog.get(collection, {}).get(id)
```

页面的入口模块在同一个文档内共享一个 Bridge 实例。两种模式使用相同的前端接口。在项目的 `sdk/` 模块中可以这样调用。

```javascript
import { Bridge } from "./bridge.js";

const bridge = new Bridge();
const controller = new AbortController();
const note = await bridge.invoke("notes.read", { collection: "personal", id: "42" },
                                 { signal: controller.signal, timeoutMs: 5000 });
const stop = await bridge.listen("notes.changed", { collection: "personal" }, renderChange);
// 视图退出时释放订阅。renderChange 是应用提供的事件回调。
await stop();
```

需要中断等待时，在调用仍在途时执行 `controller.abort()`。Promise 按请求 ID 匹配，因此可并发调用并按各自的结果更新界面。订阅需要单独授予事件权限。[JS SDK](../examples/notes/sdk/bridge.js)

## 后台任务和资源

协程在后台 asyncio 循环工作，同步函数进入线程池。长时间同步命令可在注册时指定 `with_context=True`，接收关键字参数 `context`，在工作单元之间调用 `context.check_cancelled()`。协程用 `finally` 释放资源。进程命令适合需要强制中止或隔离原生库崩溃的工作。

`context.window.set_title(text)` 和 `context.app.emit(topic, payload)` 把操作交给 UI 线程并返回 Future。通过 `context.resources.add(rows)` 可以把数据保存在当前文档的资源表中，将句柄返回页面，再由已授权的命令调用 `page(handle, offset, size)`、`release(handle)`。每个文档最多持有 64 个资源，每页最多 256 项。重载或关闭窗口会撤销旧句柄，并丢弃迟到的命令结果。[运行时用例](../tests/e2e/test_runtime.py)
