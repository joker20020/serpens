# 桌面通知插件

Serpens 0.4.0 通过可选的 `serpens-notifications` wheel 和 `@serpens-app/plugin-notifications` 前端包接入 Windows 11 x64 的 [WinRT Toast 通知](https://learn.microsoft.com/en-us/windows/apps/develop/notifications/)。两个插件包的本地版本均为 0.1.0。Ubuntu、macOS 使用相同的权限模型和前端 API。暂不支持计划发送和多按钮通知。

## Linux 与 macOS

- Ubuntu 需要打包目录中的清单及桌面会话。通过 [freedesktop.Notifications](https://specifications.freedesktop.org/notification-spec/latest/) 探测服务能力。权限无法查询时返回 `unknown`，无服务返回 `unsupported`，无动作支持时带动作的请求返回 `ACTIONS_UNAVAILABLE`。直接 D-Bus 后端只在应用运行时接收点击和关闭事件，通知服务重启会使旧 ID 失效。
- 为 deb 或 Flatpak 设置至少三段的反向域名 `app.identifier`，如 `org.example.Notes`，各段只使用字母、数字和下划线并以字母开头。启用插件后包中会包含同名 D-Bus 服务。GNOME 的 GTK 通知服务和 Flatpak 门户可通过 [GApplication 动作](https://docs.gtk.org/gio/class.Notification.html)唤醒应用，并用持久化的一次性票据重新校验类别和动作。该路径没有通用关闭回调。需要在实际桌面确认通知守护进程、后台启动策略和安装身份，不能用 Xvfb 测试推断冷启动成功。
- macOS 要求打包为具有匹配 Bundle ID 的 `.app`。使用 [UserNotifications](https://developer.apple.com/documentation/usernotifications/unusernotificationcenter) 查询设置，只有在用户操作中调用 `requestPermission` 才请求系统授权。明确未决定时直接发送返回 `PERMISSION_REQUIRED`。拒绝后引导用户到系统设置更改，随后重新查询。默认点击和用户关闭采用系统委托回调，动作消费同样检查一次性票据。上架或签名应用的交互授权、拒绝、重启点击须另行实测。
- 开发模板缺少安装身份时返回 `unsupported / NOT_INSTALLED`。构建方法与卸载边界见 [Linux 与 macOS 分发](platform-distribution.md)。

## 安装

在项目根目录执行以下命令。若 PyPI 尚未提供该插件，请按下节使用本地 wheel。

```sh
npm install @serpens-app/plugin-notifications
npm run serpens -- plugin add serpens-notifications
```

### 可选的本地构建

按[本地产物指南](release.md#用本地产物验证安装入口)创建 Vue 或 React 应用，完成首次 `uv sync`，保留构建好的 `packages/api/dist`。在 Serpens 仓库根目录执行以下命令。

```powershell
uv build --wheel --out-dir .artifacts/distribution plugins/notifications
npm ci --prefix packages/plugin-notifications
npm test --prefix packages/plugin-notifications
npm pack ./packages/plugin-notifications --ignore-scripts --pack-destination .artifacts/distribution
```

在应用根目录安装本地包，替换示例路径。uv 在 Windows 解析 WinRT，macOS 解析 PyObjC UserNotifications，Ubuntu 使用系统提供的 GI 绑定。仅使用 Python 时可以跳过前端包。

```powershell
npm install "E:/path/to/serpens-app-plugin-notifications-0.1.0.tgz"
npm run serpens -- plugin add "E:/path/to/serpens_notifications-0.1.0-py3-none-any.whl"
```

## 声明类别和动作

CLI 已写入 `[plugins.notifications]`。将以下字段合并到 `src-serpens/serpens.toml`，已有的表不要重复声明。保留稳定的 `app.id` 和 `app.identifier`。未设置后者时使用前者作为 Windows 应用身份。

```toml
[app.activation]
single_instance = true
window = "main"
restore = true

[plugins.notifications.options]
app_icon = "sdk/serpens.png"
quiet = false
capacity = 32
per_minute = 12
ttl_seconds = 3600

[plugins.notifications.options.icons]
bell = "sdk/serpens.png"

[plugins.notifications.options.categories.reminder]
actions = ["open"]
icons = ["bell"]
```

- 类别、图标、动作和通知 ID 均限 1–64 个 ASCII 字母、数字、下划线或连字符，以字母或数字开头。图标取自项目内的 PNG 文件。调用方只能传已列入本类别的图标名和动作名。省略动作时没有应用点击回调。
- 标题非空且最多 128 个字符，正文最多 1024 个字符。上面的默认值将有效记录限制为 32 条，每 60 秒最多提交 12 次，记录保留一小时。三项上限依次为 256、120、604800。替换计入频率。撤回和动作确认释放记录，超时横幅仍可能保留在通知中心。
- `quiet = true` 请求静默投递到通知中心。Windows 通知策略和免打扰设置仍然生效。

## 授权与 TypeScript 调用

在 `src-serpens/capabilities.toml` 中为需要操作通知的窗口添加下列独立授权，删除不需要的条目。每个权限按类别精确匹配。框架拒绝返回 `PERMISSION_DENIED`，不会调用平台通知接口。Python 端属于受信应用代码。

```toml
[[capabilities]]
windows = ["main"]
platforms = ["windows", "linux", "macos"]
origin = "app"

[[capabilities.grants]]
permission = "notifications:status"
allow = ["reminder"]
[[capabilities.grants]]
permission = "notifications:request"
allow = ["reminder"]
[[capabilities.grants]]
permission = "notifications:send"
allow = ["reminder"]
[[capabilities.grants]]
permission = "notifications:cancel"
allow = ["reminder"]
[[capabilities.grants]]
permission = "notifications:listen"
allow = ["reminder"]
```

在页面初始化时订阅，组件卸载时调用返回的异步取消函数。冷启动也需要订阅。应用可按 `requestId` 去重，并在监听器返回前完成业务处理。

```ts
import {
  permissionStatus, isPermissionGranted, requestPermission,
  sendNotification, cancelNotification, onAction, onClose,
} from "@serpens-app/plugin-notifications"

const category = "reminder"
const id = crypto.randomUUID()
const stopAction = await onAction(category, event => {
  if (event.action === "open") console.log(event.id, event.requestId)
})
const stopClose = await onClose(category, event => console.log(event.reason))

export async function notifyFromButton() {
  const permission = await requestPermission(category)
  if (permission.state === "denied" || permission.state === "unsupported") return permission
  return sendNotification({ category, id, title: "导出完成", body: "点击查看记录",
                            icon: "bell", action: "open" })
}

export const status = () => permissionStatus(category)
export const granted = () => isPermissionGranted(category)
export const cancel = () => cancelNotification(category, id)
export const dispose = () => Promise.all([stopAction(), stopClose()])
```

| 方法 | 结果 |
| --- | --- |
| `permissionStatus`、`requestPermission` | 返回 `{state, code}`。允许为 `granted`，拒绝为 `denied`，系统不可查询为 `unknown`，不支持为 `unsupported`。`undecided` 表示系统明确报告尚未决定。Windows 桌面没有此授权弹窗，首次发送前可能为 `unknown`。只在用户操作中调用请求方法 |
| `isPermissionGranted` | 仅在已明确允许时返回 true。要区分拒绝和未知请使用完整查询 |
| `sendNotification` | `submitted` 仅确认已提交给平台通知服务。系统拒绝或不可用返回 `denied`、`unsupported`。其他失败返回 `failed` 和具体代码，例如 `INVALID_ARGUMENT`、`NOT_OWNER`、`QUEUE_FULL`、`RATE_LIMITED` 或 `SUBMISSION_FAILED` |
| `cancelNotification` | 返回 `cancelled` 或 `failed`。相同类别和 ID 的替换、撤回仅允许原文档或原 Python 所有者操作。刷新后的新文档不能接管旧通知 |
| `onAction`、`onClose` | 点击返回类别、ID、动作和请求 ID。关闭回调仅在原文档存活、拥有监听权限且系统提供回调时触发。横幅超时不代表用户已读 |

## Python 服务

在插件激活之后使用 `app.plugin("notifications")`，例如在应用命令中调用。不要在 `create_app()` 创建应用时立即取服务。服务也提供 `permission_status`、`is_permission_granted`、`request_permission` 和 `cancel_notification(category, id)`。

```python
from uuid import uuid4

def remind(app):
    service = app.plugin("notifications")
    return service.send_notification(
        "reminder", uuid4().hex, "导出完成", body="点击查看记录",
        icon="bell", action="open", on_close=lambda reason: print(reason),
    )
```

如果由后端独占处理某个类别，在插件运行期间注册一次 `stop = service.on_action("reminder", handler)`，用 `stop()` 解除。同步回调接收与前端相同的字典，在 UI 线程执行，应尽快返回。该类别不再投递给页面，窗口恢复由回调决定。每次启动均须重新注册。关闭回调由原生事件触发，操作 UI 时使用窗口句柄的调度接口。

## Windows 安装身份和点击流程

1. `npm run serpens -- doctor` 报告身份、注册状态和类别。开发模式和目录包没有安装注册，发送返回 `unsupported / NOT_INSTALLED`。运行 `npm run serpens -- build --format installer` 后安装并启动应用。
2. NSIS 按安装范围写入 AppUserModelId 的名称、图标和私有激活协议。无需创建开始菜单快捷方式。升级替换自身记录，卸载仅移除仍归本安装所有的登记。临时状态在 `%LOCALAPPDATA%/<app.id>/notifications/`，卸载保留用户数据。
3. 通知点击只携带随机的一次性标识。应用在本地 SQLite 中保存类别、ID、动作、所有者和有效期，不保存标题或正文。替换、撤回、过期、重复领取或升级后移除的动作均不可激活。通知内容仍会由 Windows 通知中心管理。
4. 启用单实例后复用[激活队列](activation.md)。仅向已订阅、获准该类别的目标文档发送事件。目标窗口已销毁时，可在 `[plugins.notifications.options]` 指定 `fallback_window = "main"`。备用窗口也须通过权限检查。未配置时等待至激活队列过期，不广播给其他窗口。页面重载发生在确认之前时，同一请求可能再次投递。

## Windows 联合验收

准备两份新建的临时 Vue 和 React 模板，目录名与 `app.id` 相同，分别放在 `.artifacts/p11/p11-vue` 和 `.artifacts/p11/p11-react`。用本地分发包创建模板，分别通过 npm 安装两个插件的 tgz，在各自的 `src-serpens` 下执行 `uv add` 加上 [快捷键](global-shortcut.md)和通知插件 wheel。此处由构建脚本写入插件配置，勿在已有应用上运行。运行环境需要 Node、uv、NSIS、带 Tk 的 CPython 及 WebView2。

在仓库根目录依次运行。脚本会修改临时模板入口和配置，使用随机包名在当前用户范围安装测试应用，并在最后执行卸载。使用独占的、解锁的 Windows 11 测试桌面，勿与其他全局快捷键测试并发。

```powershell
uv run --no-sync python scripts/build-windows-notifications.py .artifacts/p11/p11-vue
uv run --no-sync python scripts/build-windows-notifications.py .artifacts/p11/p11-react --first isolation
foreach ($name in 'vue','react') {
    $project = ".artifacts/p11/p11-$name"
    & "$project/src-serpens/.venv/Scripts/python.exe" -X utf8 scripts/verify-windows-notifications.py $project --keys --click --license
    if ($LASTEXITCODE) { throw "Windows acceptance failed" }
}
```

[验收脚本](../scripts/verify-windows-notifications.py)默认向测试线程发送 `WM_HOTKEY`，从 WinRT 历史记录提取启动地址并交给 Windows Shell。可选参数分别启用下列桌面操作。

- `--keys` 创建一个单独的前台窗口，必要时点击其空白区域并恢复鼠标位置。核对焦点后合成 Ctrl+Alt+Shift+F8，验证托盘中的应用收到系统热键。
- `--click` 通过 Win+N 打开系统通知中心，使用 [Windows UI Automation](../scripts/invoke-test-notification.ps1) 按测试通知的随机 ID 执行点击。恢复后检查窗口句柄、通知 ID、动作、类别和事件次数。后续前台、冷启动和升级路径均使用该批真实通知的启动地址。
- `--license` 在首次安装前进入实际许可页，验证未勾选时无法继续并取消安装。

### 2026-12-15 验收记录

Windows 11 x64 完整契约测试通过 258 项，跳过 POSIX 符号链接测试。WebView2 的 Brownfield 通过 30 项，Isolation 通过 34 项，分别跳过 10 项和 6 项不适用的测试。安装版另行执行下表中的联合验收。

| 环境 | 验证范围 |
| --- | --- |
| Windows 11 x64 当前用户 | Vue 从 Brownfield 升级到 Isolation，React 从 Isolation 升级到 Brownfield。两种模式覆盖关联文件、最小化到托盘、失焦组合键、通知中心查询与点击、替换、撤回、前台激活和重复请求拒绝 |
| 安装生命周期 | 中文和英文许可页取消、静默缺参、带和不带开始菜单快捷方式、有冲突时发布回滚、旧版仍可启动、升级后处理旧通知、卸载移除安装记录和注册项 |
| [WebView2 回归](../tests/e2e/test_notifications.py) | 加载真实 wheel，在 WinRT 边界记录调用。验证未授权请求、跨类别拒绝、跨文档所有权、关闭事件和原窗口销毁后的备用窗口 |
| [策略测试](../tests/contracts/test_notifications.py) | 权限状态、输入、速率、容量、替换、撤回、过期、动作变更、重复领取及 Python 回调 |
| [Windows 安装器 CI](../.github/workflows/windows-installer.yml) | 在 Windows Server 上独立执行中英文与两种安装范围的生命周期和注册表测试。此项不覆盖 Windows 11 的交互式 UAC |

当前用户实测使用已安装的 WebView2。[已有运行时跳过引导下载](../tests/contracts/test_webview2_runtime.py)有专门的测试。物理断网启动、手动取消 UAC、跨账户使用所有用户安装版仍需在独立 Windows 11 环境复测。
