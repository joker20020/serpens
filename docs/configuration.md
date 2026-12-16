# Serpens 项目配置

开发版的 `app.deferred_windows` 见[桌面 API](desktop-api.md)。`build.before_build`、`after_build`、`resources`、`external_bins` 见[构建工具](developer-tools.md)，`localized_names` 见[平台分发](platform-distribution.md)。

从 0.3.0 起，桌面宿主、Python CLI 和 npm CLI 共用 `src-serpens/serpens.toml`。只需填写需要覆盖的字段。在已有项目中，将字段合并到同名表，保留模板生成的应用 ID、入口、窗口和图标。运行 `npm run serpens doctor` 或在桌面目录运行 `uv run --no-sync serpens doctor` 可查看生效值。修改后重启桌面应用，分发前重新打包。

## 窗口和虚拟主机

```toml
[app]
width = 1024
height = 720
startup_timeout_ms = 20000

[security.ipc]
mode = "isolation"

[security.origins]
app_host = "ui.notebook.invalid"
sdk_host = "assets.notebook.invalid"
isolation_host = "policy.notebook.invalid"
```

窗口默认宽 640、高 480，接受 1 到 32767 的整数。Windows 根据显示器 DPI 缩放，位置由系统决定。启动时等待 WebView2 环境和文档握手的超时默认各为 12000 毫秒。应用标题、图标、窗口列表、托盘和权限文件见[应用开发](development.md#项目环境与入口)。

| 字段 | 默认值 | 用途 |
| --- | --- | --- |
| `app_host` | `app.serpens.invalid` | 当前模式的顶层应用页面 |
| `sdk_host` | `sdk.serpens.invalid` | 桌面桥、启动页样式和图标 |
| `isolation_host` | `isolation.serpens.invalid` | Isolation 专用策略帧 |

三个主机名必须互不相同，使用小写 ASCII 域名并以 `.invalid` 结尾。只填主机名，不能包含端口、协议或路径。Windows 使用 WebView2 的虚拟 HTTPS 来源，Ubuntu 使用 WebKitGTK 的 `serpens://` 来源。资源来自本地，配置不开放网络访问。默认模式是 Brownfield，`--mode` 可以覆盖当次操作。

模板和旧项目中的三个默认 HTTPS 来源是保留的资源别名。宿主按项目映射 HTML、JS 和 CSS 中的别名，统一处理内容安全策略、导航、握手和消息目标。Windows 对自定义资源使用临时副本，Ubuntu 在返回资源时转换，均保留源文件。业务代码可使用相对路径和 `location.origin`。改名可能使浏览器按来源保存的数据不可见。能力表仍用 `origin = "app"`，主机名不会增加任何窗口权限。详见 [IPC 与权限](ipc-security.md)。

## 开发版应用身份

`app.identifier` 可选，用于平台身份、应用信息查询和 doctor 输出，省略时沿用 `app.id`。由点分隔的各段须以英文字母开头，其余字符可用字母、数字、下划线和连字符，总长最多 128。跨版本应保持此值不变。`app.id` 继续决定数据目录和包名。构建清单通过 `installation` 记录 identifier、format 和 scope，NSIS 的 scope 表示构建允许的范围，实际选择保存在卸载注册项中。deb 为系统安装，目录产物为 portable。

## 开发版窗口设置

0.4.0 开发版提供 `app.decorations`，默认为 `true`。关闭后由页面提供标题栏与按钮。`[app.tray]` 可设置 `open_label`、`exit_label` 和 `menu_label`，默认分别为 Open、Exit 和 Menu。指定 `menu_window` 可将已声明的次级窗口用作隐藏的菜单窗口。`menu_width` 和 `menu_height` 默认分别为 260 和 160。见[窗口与托盘](windows-and-tray.md)。

## 运行时

以下为 `[runtime]` 的默认值。各项为正整数，时间单位为毫秒。

| 字段 | 默认值 | 用途 |
| --- | ---: | --- |
| `workers` | 4 | 同步命令的线程池大小 |
| `capacity` | 32 | 运行时可接收的在途任务总数 |
| `ui_queue_capacity` | 64 | UI 调度队列容量 |
| `ui_batch_size` | 64 | 每轮处理的原生消息数上限 |
| `ui_idle_ms` | 5 | 两轮消息处理之间的等待时间 |
| `trace_limit` | 1024 | CLI 启动的宿主保留的跟踪记录数 |
| `max_pending_commands` | 8 | 每个文档的在途命令数 |
| `max_subscriptions` | 32 | 每个文档的订阅数 |
| `max_pending_events` | 16 | 每个文档等待确认的事件数 |
| `max_resources` | 64 | 每个文档持有的资源数 |
| `max_page_size` | 256 | 资源分页读取的单页条数 |
| `linux_outbox_capacity` | 64 | WebKitGTK 发送队列容量 |
| `tray_registration_timeout_ms` | 1500 | Ubuntu 托盘注册等待时间 |
| `worker_exit_timeout_ms` | 3000 | 工作进程返回结果后等待退出的时间 |
| `worker_shutdown_timeout_ms` | 5000 | 工作进程停止和回收的等待时间 |
| `async_shutdown_timeout_ms` | 2000 | 异步运行线程关闭时的等待时间 |
| `request_timeout_ms` | 5000 | 桌面桥请求超时，命令可用 `timeoutMs` 单独覆盖 |
| `startup_notice_ms` | 10000 | 显示启动较慢提示前的等待时间 |

最后两项使用 0.3.0 模板在 `sdk/bridge.js` 和 `sdk/desktop.js` 中写入的标记。旧应用升级时可对照新项目合并这两个文件，保留自己的定制。TypeScript 包直接使用当前页面的桥。IPC 协议版本、单条消息 64 KiB 上限和身份校验规则由框架统一维护。

## 已安装应用的外部入口

Windows 开发版通过 `[[build.file_associations]]` 与 `[[build.protocols]]` 声明系统入口。用 `[app.activation]` 配置接收窗口、单实例转发、恢复行为、容量和过期时间。入口和权限可以独立设置。[示例和字段约束](activation.md)

## 打包与系统组件

开发版可在 `[build.windows.installer]` 中配置简体中文、英文、语言选择框、翻译和安装范围，在 `[build.license]` 中声明许可文本和确认规则。旧项目默认英文、当前用户安装并跳过许可页。详见 [Windows 安装器配置](windows-installer.md)。

```toml
[build]
frontend_dist = "dist"
output_dir = ".artifacts/dist"
nsis_timeout_seconds = 180
update_exit_timeout_ms = 60000
maintainer = "Notebook Team <team@example.org>"
description = "Notebook desktop application"
category = "Office"
exclude = ["benchmarks", "fixtures/*.json", "*.log"]

[build.python]
mode = "cython"
include_dev = false
include_dependency_tests = false

[webview2]
request_timeout_seconds = 10
download_timeout_seconds = 45
signature_timeout_seconds = 30
install_timeout_seconds = 300
```

前两项是默认目录。npm CLI 从前端项目根目录解析它们，`frontend_dist` 要与 Vite 的 `build.outDir` 一致，且包含生成的 `index.html`。Python CLI 从执行命令的目录解析 `output_dir`。两项都必须是相对子目录，不能包含 `..`。`--output` 优先于配置。

0.5.0 的 `build.python.mode` 只接受 `cython` 和 `source`。命令行可用 `--python-mode source` 临时覆盖。见[编译条件和验证方法](release.md#应用代码打包模式)。

- `build.exclude` 追加应用目录排除项，默认空数组。按 Python `Path.match` 匹配相对路径，匹配目录会跳过整棵子树。禁止绝对路径和 `..`。若排除了入口、权限文件或声明的资源，构建会失败。
- 两种模式都默认排除应用内的 `test/`、`tests/`、`test_*.py`、`*_test.py`、`conftest.py`、虚拟环境、缓存、`.env*`、常用私钥文件、`pyproject.toml`、`uv.lock` 和 `.map`。带 `.serpens-generated` 标记的前端输出只保留当前 IPC 模式。仍需自行检查自定义文件和敏感内容。
- `include_dev = true` 保留 uv 锁文件中仅由 dev 组引入的已安装依赖。默认保留与运行时共享的依赖。
- `include_dependency_tests = true` 保留标准库和第三方包中的 `test/`、`tests/`。个别库会在运行时导入这些模块。这个开关不影响应用自己的测试目录。

`nsis_timeout_seconds` 控制 Windows 安装包编译时间。`update_exit_timeout_ms` 控制更新安装时等待旧应用退出的时间，Windows 由新安装器读取构建时的值，Ubuntu 由更新插件读取当前应用配置。Debian 包默认维护者为 `Serpens`，描述为应用 ID 加 ` desktop application`，桌面分类为 `Utility`。维护者和描述须为单行文本，分类填写一个桌面分类标识符。

`[webview2]` 中列出的是 Windows 缺少运行时时的默认超时，依次控制单次网络操作、下载、签名检查和安装。下载地址与签名校验规则由框架维护。应用更新服务的网络参数另见 [updater.toml](updater.md)。
