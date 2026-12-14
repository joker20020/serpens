# Windows 文件关联、URL 协议和窗口激活

Serpens 0.4.0 开发版支持 Windows 11 x64 的 NSIS 安装包。Brownfield 与 Isolation 使用相同的事件和权限。请用[同批次的框架 wheel、CLI 和 API](release.md#用本地产物验证安装入口)。开发命令和目录包不会修改系统关联。Ubuntu 和 macOS 的桌面入口见[平台分发](platform-distribution.md)。

[Windows 通知插件](notifications.md)复用相同的激活队列。通知使用独立协议和 `notifications:listen` 权限，普通 URL 订阅不能读取通知动作。无需在 `build.protocols` 中声明内部协议。

## 声明入口

假设笔记应用希望打开 `.snote` 文件和 `serpens-notes://open/view?id=42` 链接。在 `src-serpens/serpens.toml` 中添加以下表。文件和 URL 可单独配置，开发者应将示例扩展名和协议替换为自己应用使用的名称。

```toml
[app.activation]
single_instance = true
window = "main"
restore = true
capacity = 32
ttl_seconds = 60

[[build.file_associations]]
id = "note"
extensions = ["snote"]
name = "Serpens Note"
mime = "application/x-serpens-note"
icon = "icons/serpens.ico"

[[build.protocols]]
id = "open-note"
schemes = ["serpens-notes"]
hosts = ["open"]
paths = ["/view"]
```

| 字段 | 约束 |
| --- | --- |
| `id` | 文件和协议共用一组唯一 ID。以小写英文字母开头，允许小写字母、数字、短横线和下划线，最多 48 个字符 |
| `extensions` | 小写、不带点，每项对应文件的最后一个扩展名。禁止重复和保留的可执行文件类型 |
| `name`、`mime`、`icon` | 必填单行显示名。可选 MIME 类型和项目内已有的相对路径 `.ico` 图标 |
| `schemes` | 唯一的小写自定义协议名，不含冒号。框架拒绝 HTTP、HTTPS、file 等保留协议及已被占用的协议 |
| `hosts`、`paths` | 主机必填，使用小写域名形式。路径逐字匹配，默认只允许根路径，省略路径也按根路径处理。允许示例中的查询字符串 |
| `single_instance` | 默认关闭。开启后按应用、当前用户和 Windows 会话复用运行中的实例。再次启动普通快捷方式也会请求恢复窗口 |
| `window`、`restore` | 默认投递给配置中的首个窗口。应选择长期存活的业务窗口。默认恢复隐藏或最小化的窗口并请求焦点，最终焦点由系统决定。设为 `false` 可只投递事件 |
| `capacity`、`ttl_seconds` | 队列默认 32 条、有效期 60 秒。可配置为 1–1024 条、1–3600 秒。多文件按整批校验和接收 |

系统打开文件时会传入本地绝对路径。文件须存在，网络共享路径、目录和未声明的扩展名都会被拒绝。链接只允许配置中的协议、主机和路径。禁止用户信息、端口、无效百分号编码、无效 UTF-8 和控制字符。每个输入最多 4096 个字符。原始链接中的查询参数和片段由应用检查。

## 授权与接收

在 `src-serpens/capabilities.toml` 授予目标窗口对应的权限。以下配置可作为独立能力表追加到模板中。仅启用一种入口时只加对应授权。保留模板已有的业务权限。

```toml
[[capabilities]]
windows = ["main"]
platforms = ["windows"]
origin = "app"

[[capabilities.grants]]
permission = "serpens:open-file"
allow = ["note"]

[[capabilities.grants]]
permission = "serpens:open-url"
allow = ["open-note"]
```

在主窗口初始化时注册监听。以下 TypeScript 示例将文件名或笔记编号写入应用中的 `<output id="opened">`，可在组件卸载时调用 `stopListening()`。

```ts
import { onOpen } from "@serpens-app/api/activation";

const output = document.querySelector<HTMLOutputElement>("#opened")!;
const stopFiles = await onOpen("file", "note", ({ value }) => {
  output.textContent = value.split(/[\\/]/).pop() ?? "";
});
const stopLinks = await onOpen("url", "open-note", ({ value }) => {
  const id = new URL(value).searchParams.get("id");
  if (id && /^[0-9]{1,12}$/.test(id)) output.textContent = id;
});

export async function stopListening() {
  await Promise.all([stopFiles(), stopLinks()]);
}
```

原生 JS 可用 `window.serpens.listen("serpens.activation.file", {route: "note"}, handler)` 和 `window.serpens.listen("serpens.activation.url", {route: "open-note"}, handler)`。事件包含 `requestId`、`kind`、`route` 和 `value`。最后一项为路径或原始 URL。打开事件只传递数据，不授予前端读取文件、执行命令、改变默认应用或打开其他 URL 的权限。若业务需要读取文件，应在已授权的 Python 命令中独立校验访问范围和文件状态。

## 交付和失败语义

- 安装器为每个入口生成带独立参数的打开命令。外部参数与框架的诊断参数分开处理。无效输入不会进入应用命令处理器。外部输入被拒绝时退出码为 10，队列已满或主实例已退出导致无法入队时为 11。
- 首次启动等待目标文档完成握手和授权订阅。之后的请求使用同一事件通道。单实例模式在当前用户的本地应用目录下使用文件锁和 SQLite 队列。未确认的路径或链接可能暂存到磁盘，确认后清空内容，过期后清理，正常退出和新主实例接管时清空队列。关闭单实例时外部请求使用当前进程的内存队列。
- 桥接层在回调结束时确认事件，包括回调抛出异常时。显式取消订阅会结束对应的在途投递。文档在确认前重载时，新订阅可能再次收到同一 `requestId`。涉及业务写入时请据此去重。主动打开同一文件两次会得到不同的 ID。确认代表事件已交付，业务操作的结果由应用自行记录。

## 安装、升级和验收

运行 `npm run serpens -- build --mode isolation` 或在 `src-serpens/` 运行 `uv run --no-sync python -m serpens build --format installer --mode isolation`。安装后通过文件的“打开方式”选择应用，或在 Windows 的运行对话框输入示例链接。将应用最小化到托盘后再打开另一个文件，确认原窗口恢复。

安装器按[安装范围](windows-installer.md)登记应用专属 ProgID、图标、打开命令、OpenWithProgids 和应用能力，保留用户的默认应用选择。升级时比较已保存的注册记录和当前值，按新清单更新或移除。遇到已有协议或注册冲突时，安装器返回 3，保留原安装。卸载仅清理仍归本应用管理的值。参考 [Windows 文件类型](https://learn.microsoft.com/en-us/windows/win32/shell/fa-file-types) 和[默认应用机制](https://learn.microsoft.com/windows/apps/develop/windows-integration/default-apps-platform)。

在安装了 NSIS、uv 和 WebView2 的 Windows 测试桌面，从仓库根目录运行以下命令。脚本会临时安装随机命名的测试应用，在真实 Windows Shell 中指定文件的 ProgID 并打开自定义链接，验证隐藏窗口恢复、并发打开、冲突回滚、从 Brownfield 到 Isolation 的跨版本升级及卸载。测试不会更改默认应用。

```powershell
uv run --locked python scripts/verify-windows-activation.py
```

[启动参数和队列测试](../tests/contracts/test_activation.py) · [注册归属和回滚](../tests/contracts/test_associations.py) · [跨文档权限回归](../tests/e2e/test_activation.py) · [安装验收脚本](../scripts/verify-windows-activation.py)
