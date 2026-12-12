# 开发和启用插件

仓库提供一个独立的签名更新插件，可作为应用依赖安装。接入和发布方法见[自动更新](updater.md)。

插件可以通过 `ctx.config` 读取当前项目配置。应用完成窗口握手后调用 `app_ready(app, profile)`。后台任务可用传入的 AppHandle 发送事件，或调用 `app.quit()` 请求宿主沿正常生命周期退出。

Serpens 从应用的 uv 环境发现已安装 wheel 的元数据。应用先选择插件发行包，能力表再决定哪些窗口可以调用其中的操作。下面以随仓库交付的 notes 插件为例。

## 在 wheel 中声明接口

1. 在发行项目的 `pyproject.toml` 中登记入口点。组名为 `serpens.plugins`，入口名与插件 ID 相同，值指向创建插件实例的零参数工厂。
2. 在入口模块所属的顶层 Python 包中放置 `serpens-plugin.toml`，和业务资源一起打进 wheel。声明 `id`、`plugin_api = 1`、`command_api = 1`、支持平台以及 `requires_plugins`。后者填写需要先初始化的插件 ID。Python 库依赖仍在发行项目元数据中声明。
3. 命令和事件使用 `notes.read` 形式的名称。为命令定义 input、output，为事件定义 payload。描述采用封闭对象，所有 properties 均须列入 required，并设置 `additionalProperties = false`。每个操作只能映射到一个权限。权限名使用 `notes:read` 形式，scope 的 `kind` 为 `exact-set`，`argument` 指向字符串字段。

```toml
[project.entry-points."serpens.plugins"]
notes = "serpens_notes.plugin:create_plugin"
```

完整字段、权限组与包布局见[插件描述](../examples/plugins/notes/src/serpens_notes/serpens-plugin.toml)和[发行项目配置](../examples/plugins/notes/pyproject.toml)。

## 加载和清理

工厂返回实现 `setup(ctx)` 的对象。在 setup 中用 `ctx.bind("notes.read", handler)` 绑定已声明的命令，用 `ctx.state` 保存本实例状态，用 `ctx.on_close(callback)` 登记清理。事件会根据描述注册。资源应在创建后立即登记清理，这样后续插件初始化失败时也能回收。框架按依赖顺序激活，全部成功后发布注册表，退出或回滚时逆序清理。[可运行的插件](../examples/plugins/notes/src/serpens_notes/plugin.py)

在应用环境安装该 wheel，并在应用的 `serpens.toml` 中选择它。

```toml
[plugins.notes]
distribution = "serpens-notes"
enabled = true
```

`doctor` 会检查已启用发行包的唯一入口、模块归属、API 版本、平台、命令权限映射和依赖关系。查看输出中的 `plugins` 及 `windows` 字段，可以区分插件已发现、窗口已获授权这两个条件。移除插件时一并清理能力表对其权限的引用。[发现、回滚与清理测试](../tests/contracts/test_plugins.py)

## 将命令交给 Python 工作进程

在命令描述中声明同一 wheel 内的模块级入口，例如 `worker_entry = "serpens_notes.worker:read"`，在应用的 `[plugins.notes]` 中加入 `process_commands = ["notes.read"]`。插件也可在命令描述中用 `executor = "process"` 指定默认执行方式。setup 仍需绑定该命令，页面继续调用原名称。应用自有命令可以通过 `App.process_command(..., entry="模块:函数", root=项目目录)` 注册。

核心授权后才创建子进程，每个任务独占一个解释器进程。父子进程用私有管道传送带长度前缀的 JSON，并关联当前任务与文档请求。入口按关键字接收已校验参数，自己打开所需资源。管道中断或进程崩溃时，当前请求以 `WORKER_EXITED` 结束。下一次调用启动新进程，有副作用的操作由业务决定是否重试。取消、文档退役和应用关闭都会触发回收。[worker 入口](../examples/plugins/notes/src/serpens_notes/worker.py) · [进程故障与恢复回归](../tests/e2e/test_extensions.py)
