# 桌面插件

Serpens 0.4.0 提供 23 个独立插件 wheel，另有独立的[更新插件](updater.md)。它们共用 `@serpens-app/plugin-desktop` 类型客户端。只安装需要的 wheel，每个插件单独启用，默认没有窗口权限。已公开的 0.3.0 不能使用这些接口。另见[快捷键](global-shortcut.md)和[通知](notifications.md)。

## 安装和授权

在已执行 `uv sync` 的应用根目录安装客户端和所需的插件。插件的 Python 分发名为 `serpens-<插件 ID>`，例如下方的 `store` 和 `cli`。权限配置见下文。PyPI 分批上架插件，若所需包尚不可用，请按下方说明从同版源码构建 wheel。

```sh
npm install @serpens-app/plugin-desktop
npm run serpens -- plugin add serpens-store
npm run serpens -- plugin add serpens-cli
```

### 可选的本地构建

先按[本地产物指南](release.md#用本地产物验证安装入口)从当前源码构建框架、CLI 和 API，创建应用并在 `src-serpens` 执行 `uv sync`。在框架仓库根目录运行以下命令。

```powershell
uv run --no-sync python plugins/desktop/build.py store cli
npm ci --prefix packages/plugin-desktop
npm test --prefix packages/plugin-desktop
npm pack ./packages/plugin-desktop --ignore-scripts --pack-destination .artifacts/desktop-plugins
```

省略插件 ID 时一次生成 23 个 wheel。插件目录、平台约束和依赖定义在[声明表](../src/serpens/extensions/catalog.py)，[构建器](../plugins/desktop/build.py)生成各自的入口、命令和权限清单，再通过 uv 独立打包。每个 wheel 仅注册自己的服务。按功能分组的 [Python 实现](../src/serpens/extensions/)随框架提供。更新器保持既有 wheel 和命令格式。

在应用根目录将以下路径替换为刚生成的产物。需要 Python 调用时可跳过 npm 客户端。

```powershell
npm install "E:/path/to/serpens-app-plugin-desktop-0.1.0.tgz"
npm run serpens -- plugin add "E:/path/to/serpens_store-0.1.0-py3-none-any.whl"
npm run serpens -- plugin add "E:/path/to/serpens_cli-0.1.0-py3-none-any.whl"
```

CLI 会在 `serpens.toml` 写入插件的发行包名称和开关。把下面这段加到 `capabilities.toml`。应用可按需调整窗口、平台和作用域。

```toml
[[capabilities]]
windows = ["main"]
platforms = ["windows", "linux", "macos"]
origin = "app"
[[capabilities.grants]]
permission = "store:get"
allow = ["preferences"]
[[capabilities.grants]]
permission = "store:set"
allow = ["preferences"]
[[capabilities.grants]]
permission = "store:listen"
allow = ["preferences"]
```

```ts
import {store} from "@serpens-app/plugin-desktop"

const stop = await store.onChange("preferences", event => console.log(event.key))
await store.set("preferences", "theme", "light")
const theme = await store.get<string>("preferences", "theme")
console.log(theme.data)
await stop()
```

Python 在插件激活后的应用命令中可直接调用服务。下例中 `app` 是创建的 Serpens 应用，`context` 为调用方的 CommandContext。需要窗口、应用事件和取消时传入原 context，纯后端操作可省略。受信任的 Python 服务调用不自动继承前端授权，避免将任意服务名和操作名透传给后端。

```python
def save_theme(app, context):
    return app.plugin("store").call(
        "set", "preferences", context=context, key="theme", value="light"
    )
```

## 接口与权限

下表中 ID 对应 wheel 名称 `serpens-<id>`，命令名为 `<id>.<操作>`，权限为 `<id>:<操作>`。每项分别精确匹配 `scope`，拒绝规则优先。普通命令的 IPC 参数为 `{scope, params}`，Python 返回 `{ok, code, value}`。客户端自动解包 value，失败抛出错误。未授权时由框架拒绝，代码为 `PERMISSION_DENIED`。监听权限为 `<id>:listen`。详见[类型声明源码](../packages/plugin-desktop/src/index.ts)。

| 插件 ID | 命令操作 | 授权作用域与限制 |
| --- | --- | --- |
| cli | schema | `launch`。通过 `cli.onArguments` 订阅含 requestId、argv 的启动事件 |
| singleinstance | status | `launch`。需启用单实例，`singleInstance.onActivate` 监听无业务参数的重复启动 |
| deeplink | routes、validate | [协议路由](activation.md)的 ID。接收打开事件仍需 `serpens:open-url`，通过 `deepLink.onOpen` 订阅 |
| autostart | status、enable、disable | `app`。当前用户登录启动项。需要稳定的安装位置，应用应在用户确认后开启 |
| process | exit、restart | `app`。退出前保存数据。重启仅适用于带启动器的安装包 |
| dialog | open、save、confirm | 预设对话框 ID。Windows 需要 Tk，Ubuntu 使用 GTK，macOS 使用 AppKit。取消返回 null 路径或 false，选择路径不自动授予文件权限 |
| clipboard | read、write、image、paste | 文本用 `text`，图像用 `image`。Windows 使用 RGB DIB，Ubuntu 使用 [GDK 剪贴板](https://docs.gtk.org/gdk4/class.Clipboard.html)，macOS 使用 [NSPasteboard](https://developer.apple.com/documentation/appkit/nspasteboard)。IPC 传输 Base64 PNG，图像最多 1024² 像素，返回体另受 IPC 大小限制 |
| opener | open、reveal | 预设 HTTPS 地址或项目内文件的 ID。在文件管理器中定位，Linux 打开父目录 |
| positioner | position | 当前窗口标签，按当前显示器工作区或可选的 `relative` 物理像素矩形 `{x,y,width,height}` 对齐，限制在当前工作区内 |
| windowstate | save、restore | 当前窗口标签，保存最大化状态、外框大小和相对工作区的位置。恢复时收回越界部分。依赖宿主提供原生坐标能力，Wayland 不保证可定位 |
| fs | read、write、list、mkdir、remove、watch、unwatch | 应用私有目录 ID。相对路径必须用正斜杠。支持 UTF-8、Base64，单文件读写最多 40 KiB，禁止越界路径和非空目录递归删除。每个服务最多 16 个轮询监听，文档退出时释放 |
| persistedscope | status、revoke | 需要持久同意的 fs 目录 ID。仅后端能授予，不能代替静态权限 |
| store | get、set、delete、keys | 键值库 ID。SQLite 持久化，变更事件只包含键名和操作 |
| sql | execute | 固定语句 ID。只接受位置参数，按数据库顺序执行迁移并核对已应用摘要，迁移失败回滚 |
| stronghold | status、get、set、delete、lock | 私有库 ID。Python 解锁的 scrypt 和 AES-GCM 加密记录。与 IOTA Stronghold 文件格式不兼容 |
| http | get、post | 指定端点 ID。仅允许 HTTPS，回环地址可用 HTTP。GET 重定向需精确声明地址。文本响应最多 40 KiB |
| upload | upload、download | 指定端点 ID。通过 `transfer` 调用，监听 progress，使用 AbortSignal 取消。上限 8 MiB |
| websocket | connect、send、receive、disconnect | 指定 WS 端点 ID。外部仅允许 WSS，禁止重定向。按文档持有，调用 `websocket.close` 后可重连。接收数据使用 Base64 |
| localhost | start、stop | 静态资源集 ID。仅回环随机端口和显式路径。任一本机进程可访问该端口，不要配置私有文件 |
| os | info | `system`、`version`、`release`、`arch` 分别授权 |
| geolocation | request、position | `current`。由系统决定是否允许，仅当前已获准文档可发起单次定位 |
| log | write | 日志 ID。每条最多 4096 字符，每份 256 KiB，保留 3 份备份。不要记录敏感数据 |
| shell | run | 由开发者指定的程序 ID，只能运行预设绝对路径和固定参数。最多 4 个直接子进程，取消、30 秒超时或退出时终止。仅返回退出码 |
| updater | status、check、download、install | 继续使用[更新通道和原有权限](updater.md)。提供 `updater` 类型客户端 |

## 配置示例

在已安装对应插件的 `src-serpens/serpens.toml` 中按需合并。作用域 ID 使用小写英文字母开头，后续可有数字、下划线或连字符，最多 48 字符。禁用的插件无需声明任何选项。

```toml
[app.activation]
single_instance = true
window = "main"

[plugins.cli.options]
arguments = ["view", "note"]

[plugins.dialog.options.resources.delete]
title = "删除记录"
message = "确认删除这条记录吗？"

[plugins.opener.options.resources.help]
url = "https://example.org/help"

[plugins.fs.options]
require_approval = ["notes"]
[plugins.persistedscope.options.resources.notes]

[plugins.sql.options.migrations]
notes = ["CREATE TABLE notes (body TEXT NOT NULL)"]
[plugins.sql.options.resources.insert]
database = "notes"
statement = "INSERT INTO notes VALUES (?)"
[plugins.sql.options.resources.list]
database = "notes"
statement = "SELECT body FROM notes LIMIT 100"

[plugins.http.options.resources.catalog]
url = "https://example.org/catalog"
redirects = ["https://example.org/v2/catalog"]
[plugins.upload.options.resources.report]
url = "https://example.org/report"
[plugins.websocket.options.resources.live]
url = "wss://example.org/events"
[plugins.localhost.options.resources.preview.files]
"/logo.png" = "sdk/serpens.png"

[plugins.shell.options.resources.preview]
program = 'C:\Applications\Example\preview.exe'
args = ["--preview"]
```

已安装应用可使用 `--serpens-args --view=notes --note=42`。每项必须是唯一且已声明的 `--名称=值`，最多 32 项，每值最多 256 字符。启动和二次转发使用同一队列，前端通过 `cli.onArguments` 接收。文件、协议及通知分别保留各自权限。

```python
# 在受信后端完成用户同意流程之后执行
app.plugin("persistedscope").grant("notes")
# 密码由应用的 Python 端获取，只在当前进程解锁
app.plugin("stronghold").unlock("vault", password_bytes)
```

```ts
import {fs, sql, http, transfer} from "@serpens-app/plugin-desktop"

await fs.write("notes", "intro.txt", "你好")
await sql.execute("insert", ["你好"])
const abort = new AbortController()
const response = await http.get("catalog", {signal: abort.signal})
const stop = await transfer.onProgress("report", p => console.log(p.done, p.total))
try {
  await transfer.download("report", {signal: abort.signal})
} finally {
  await stop()
}
```

文件、数据库、日志、加密库和持久同意记录位于应用数据目录的 `extensions` 下，按服务和作用域分隔，卸载保留。大文件传输使用 `app.plugin("upload").directory("report")` 下的 `outgoing.bin` 和 `incoming.bin`，开发者从后端准备和读取这些文件。小文件可在 `transfer.upload` 的第二个参数传入 Base64。取消在网络块之间生效，单次网络 I/O 超时为 5 秒。

## 前台定位

按需将 `geolocation:request` 与 `geolocation:position` 两项权限的 `current` 作用域分别授权给指定窗口。在用户主动点击后调用 `geolocation.request()`。仅当结果中的 `state` 为 `allowed` 时再调用 `geolocation.position()`。结果包含 `latitude`、`longitude`、`accuracy`。每个文档独立授权，导航后要重新请求。用户可在系统设置中撤销授权。服务不可用、未安装或拒绝时不会回退到 IP 定位。

- Windows 使用 [WinRT 前台权限请求](https://learn.microsoft.com/en-us/uwp/api/windows.devices.geolocation.geolocator.requestaccessasync)。
- Ubuntu 24.04 的 deb 包按需依赖 `geoclue-2.0`，使用 Gio 的系统 D-Bus 和 [GeoClue Client](https://www.freedesktop.org/software/geoclue/docs/gdbus-org.freedesktop.GeoClue2.Client.html)。需要系统位置服务及授权代理、正常安装在 `/opt/<id>` 的应用和对应的 desktop 文件。请求城市级精度，单次调用后停止并注销客户端。系统可能会在下一次调用时再次提示。同一插件不在临时目录中借用其他应用的 desktop 身份。
- macOS 使用 [Core Location 授权](https://developer.apple.com/documentation/corelocation/requesting-authorization-to-use-location-services)。打包前必须在 `[plugins.geolocation.options]` 配置说明，例如 `usage_description = "查询附近的图书馆"`。框架将用途写入 Info.plist。App Store 沙箱签名还必须显式提供 `com.apple.security.personal-information.location` 权限。只在前台 .app 中请求使用期间授权。

[定位测试](../tests/contracts/test_desktop_geolocation.py)验证拒绝、同意、系统撤权、客户端释放及打包元数据。测试用的是受控系统接口，未读取用户的真实位置。

## 当前用户的启动项与卸载

Windows 将当前安装路径写入当前用户的 Run 项。NSIS 升级时仅迁移旧命令完整匹配的启动项。Ubuntu 的 deb、rpm 等常规系统包需要稳定的 `/opt/<id>` 和 `/usr/bin/<id>`，通过 [XDG Autostart](https://specifications.freedesktop.org/autostart/latest/) 在当前用户配置目录创建 `autostart/serpens-<id>.desktop`。只有内容完全匹配时才删除，其他程序和用户修改过的同名项会保留。macOS 13 及以上的已安装 .app 使用 [SMAppService](https://developer.apple.com/documentation/servicemanagement/smappservice)，系统可能要求用户在设置中批准，批准前 `enabled` 为 false。

卸载前退出应用，在当前用户身份下通过已安装的启动器传入 `--serpens-uninstall-cleanup` 清理该用户的启动项和临时数据。例如 Linux 可运行 `/usr/bin/<id> --serpens-uninstall-cleanup`，macOS 可运行 `/Applications/<名称>.app/Contents/MacOS/<id> --serpens-uninstall-cleanup`。系统包管理器卸载或直接删除 .app 不保证运行此步骤。仅清理缓存时使用 `--serpens-clean-cache`，保留登录启动设置。用户文件和持久数据默认保留。

从 Python 后端调用 GTK 或 AppKit 的对话框和剪贴板时，请在同步命令处理器中传入 `context=context`，让服务通过宿主调度到 UI 线程。前端 IPC 会自动传入上下文。[跨平台适配合约](../tests/contracts/test_desktop_native.py)使用受控的 GTK、AppKit 和系统登录项接口，Ubuntu 与 macOS 的实际桌面操作仍需分别验收。

## 验证边界

运行原生用例时设置 `SERPENS_TEST_ALL_DESKTOP_PLUGINS=1`，测试将构建、安装并加载当前平台支持的全部独立插件。在 Windows 上覆盖 23 个插件的未授权窗口调用，允许分支验证 Store、OS、CLI 和单实例事件。默认只安装上述四个插件。测试通过 `--no-deps` 安装本地 wheel，其他插件的系统交互另见[受控适配器用例](../tests/contracts/test_desktop_interaction.py)。该用例还覆盖开机启动项随 NSIS 升级迁移、卸载清理以及保留其他应用的同名值。

[策略测试](../tests/contracts/test_desktop_plugins.py)覆盖文件作用域、授权撤回、数据库事务、密钥、资源释放和窗口几何计算。[回环传输测试](../tests/contracts/test_desktop_transports.py)包含 HTTP 重定向、上传、取消及可选的 WebSocket 回显。WebSocket 用例需要 `websocket-client` 和 `websockets`。运行 [WebView 集成测试](../tests/e2e/test_desktop_plugins.py)需要 uv 和对应桌面宿主。模拟的几何、受控的系统授权和启动测试不能代表各系统的实际交互。应用发布前仍需在安装环境复核开机启动、剪贴板、对话框、定位同意、跨显示器恢复以及实际签名升级。
