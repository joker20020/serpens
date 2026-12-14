# 开发和启用插件

参阅[桌面插件索引](desktop-plugins.md)，按需安装独立 wheel。全局快捷键、通知和更新仍有各自的插件文档。

仓库提供独立的[签名更新插件](updater.md)、[全局快捷键插件](global-shortcut.md)和[系统通知插件](notifications.md)。其余 23 个可选包见[桌面插件](desktop-plugins.md)。

插件可以通过 `ctx.config` 读取当前项目配置。应用完成窗口握手后调用 `app_ready(app, profile)`。后台任务可用传入的 AppHandle 发送事件，或调用 `app.quit()` 请求宿主沿正常生命周期退出。

Serpens 从应用的 uv 环境发现已安装 wheel 的元数据。应用先选择插件发行包，能力表再决定哪些窗口可以调用其中的操作。下面以随仓库交付的 notes 插件为例。

## 通过 CLI 安装

在 `src-serpens/` 中完成首次 `uv sync` 后，可以用发行包名、版本约束或本地 wheel 安装插件。以下命令从 Vue 或 React 项目根目录运行。使用包名时，发行包应可从项目配置的 Python 包索引获取。

```text
npm run serpens -- plugin add "serpens-notes==0.1.0"
npm run serpens -- plugin add "/path/to/serpens_notes-0.1.0-py3-none-any.whl"
```

纯 Python 项目可在 `src-serpens/` 中运行 `uv run --no-sync serpens plugin add "/path/to/serpens_notes-0.1.0-py3-none-any.whl"`。命令在由锁文件重建的临时环境中验证插件与应用的注册配置，因此应用入口依赖应在 `pyproject.toml` 中声明。验证通过后更新项目环境、`pyproject.toml`、`uv.lock` 和 `serpens.toml`。使用 `doctor` 检查发现结果，再按插件的权限说明为所需窗口修改 `capabilities.toml`。[权限与作用域](ipc-security.md)

## 在 wheel 中声明接口

1. 在发行项目的 `pyproject.toml` 中登记入口点。组名为 `serpens.plugins`，入口名与插件 ID 相同，值指向创建插件实例的零参数工厂。
2. 在入口模块所属的顶层 Python 包中放置 `serpens-plugin.toml`，和业务资源一起打进 wheel。声明 `id`、`plugin_api = 1`、`command_api = 1`、支持平台以及 `requires_plugins`。后者填写需要先初始化的插件 ID。Python 库依赖仍在发行项目元数据中声明。
3. 命令和事件使用 `notes.read` 形式的名称。为命令定义 input、output，为事件定义 payload。描述采用封闭对象，所有 properties 均须列入 required，并设置 `additionalProperties = false`。每个操作只能映射到一个权限。权限名使用 `notes:read` 形式，单项 scope 的 `kind` 为 `exact-set`，`argument` 指向字符串字段。开发版支持宿主进程内命令使用 `each-of` 指向数组字段，数组须由不重复的非空字符串组成且至少有一项。每项都须通过授权，任一失败均不进入处理函数。见[快捷键插件描述](../plugins/global-shortcut/src/serpens_global_shortcut/serpens-plugin.toml)。

```toml
[project.entry-points."serpens.plugins"]
notes = "serpens_notes.plugin:create_plugin"
```

完整字段、权限组与包布局见[插件描述](../examples/plugins/notes/src/serpens_notes/serpens-plugin.toml)和[发行项目配置](../examples/plugins/notes/pyproject.toml)。

开发版插件清单中的 `platforms` 支持 `windows`、`linux` 和 `macos`。每个插件应只声明经过验证的平台。应用的 `capabilities.toml` 还需单独为对应的平台、来源、窗口和作用域授权。更新能力取决于平台及安装包格式，详见[更新插件](updater.md)。

## 加载和清理

工厂返回实现 `setup(ctx)` 的对象。在 setup 中用 `ctx.bind("notes.read", handler)` 绑定已声明的命令，用 `ctx.state` 保存本实例状态，用 `ctx.on_close(callback)` 登记清理。事件会根据描述注册。资源应在创建后立即登记清理，这样后续插件初始化失败时也能回收。框架按依赖顺序激活，全部成功后发布注册表，退出或回滚时逆序清理。[可运行的插件](../examples/plugins/notes/src/serpens_notes/plugin.py)

安装后，应用的 `serpens.toml` 声明启用的插件。

```toml
[plugins.notes]
distribution = "serpens-notes"
enabled = true
```

`doctor` 会检查已启用发行包的唯一入口、模块归属、API 版本、平台、命令权限映射和依赖关系。查看输出中的 `plugins` 及 `windows` 字段，可以区分插件已发现、窗口已获授权这两个条件。移除插件时一并清理能力表对其权限的引用。[发现、回滚与清理测试](../tests/contracts/test_plugins.py)

## 开发版的文档生命周期与 Python 服务

插件可从 `ctx.options` 读取 `[plugins.<id>.options]` 的独立副本，在 setup 期间调用一次 `ctx.provide(service)`。全部插件激活成功后，Python 可用 `app.plugin("<id>")` 取得服务。未提供服务、未激活或已关闭时抛出 `KeyError`。该接口不向网页注册命令。

对使用 `ctx.bind(..., with_context=True)` 的命令，`context.window` 绑定调用命令的文档。`window.run_on_ui(callback)` 调度短同步操作，`window.on_close(callback)` 登记导航和关窗时的逆序清理，`window.emit(topic, payload)` 仅发给该文档的已授权订阅。三者均返回 Future。每个文档的清理函数数量受 `runtime.max_resources` 限制。先等待清理登记成功再分配原生资源。文档失效后排队的操作会失败。

```python
import asyncio

async def start(*, action, context):
    window = context.window
    await asyncio.wrap_future(window.on_close(lambda: release(action)))
    await asyncio.wrap_future(window.run_on_ui(lambda: acquire(action)))
    return {"active": True}
```

上例中的 `acquire` 和 `release` 由插件实现，清理需允许操作未执行的情况。应用级操作使用 `context.app.run_on_ui(callback)`，生命周期持续到应用退出。所有窗口与应用操作只在宿主进程中可用。避免在 UI 线程同步等待 Future。

## 将命令交给 Python 工作进程

在命令描述中声明同一 wheel 内的模块级入口，例如 `worker_entry = "serpens_notes.worker:read"`，在应用的 `[plugins.notes]` 中加入 `process_commands = ["notes.read"]`。插件也可在命令描述中用 `executor = "process"` 指定默认执行方式。setup 仍需绑定该命令，页面继续调用原名称。应用自有命令可以通过 `App.process_command(..., entry="模块:函数", root=项目目录)` 注册。

核心授权后才创建子进程，每个任务独占一个解释器进程。父子进程用私有管道传送带长度前缀的 JSON，并关联当前任务与文档请求。入口按关键字接收已校验参数，自己打开所需资源。管道中断或进程崩溃时，当前请求以 `WORKER_EXITED` 结束。下一次调用启动新进程，有副作用的操作由业务决定是否重试。取消、文档退役和应用关闭都会触发回收。[worker 入口](../examples/plugins/notes/src/serpens_notes/worker.py) · [进程故障与恢复回归](../tests/e2e/test_extensions.py)
