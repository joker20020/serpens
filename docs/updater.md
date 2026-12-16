# 自动更新

Serpens Updater 是独立 wheel。应用启动后立即检查更新，默认每小时检查一次。可启用后台下载，安装由应用在用户确认后发起。GitHub Releases 和自托管 HTTPS 使用相同的签名清单。

## 启用插件

**Windows 升级到 Serpens 0.5**　使用新版 NSIS 安装目录的应用需要 Python 插件 **0.1.2 或更高版本**。在现有项目的 `src-serpens/` 中运行 `uv add "serpens-updater>=0.1.2"`，再重新构建安装包。0.1.2 兼容旧的 `payload-<hash>` 和新的 `versions/<版本>-<hash>`，会核对活动版本、目录和安装范围。仅更新 npm 客户端无法升级安装逻辑。

首次接入时，在已经执行 `uv sync` 的项目根目录安装 Python 插件与可选的 TypeScript 客户端。进度、诊断和重试接口需要插件 0.1.1 或更高版本。

```sh
npm run serpens -- plugin add serpens-updater
npm install @serpens-app/plugin-updater
```

纯 Python 项目可在 `src-serpens/` 运行 `uv run --no-sync serpens plugin add serpens-updater`。先完成下文的签名源和窗口权限配置，再从前端调用更新器。

```ts
import { updater, type UpdateEvent } from "@serpens-app/plugin-updater"

const stop = await updater.onChange("stable", (event: UpdateEvent) => {
  console.log(event.channel, event.state, event.downloadedBytes)
})
const result = await updater.check("stable", { timeoutMs: 35_000 })
console.log(result.state, result.version)
await stop()
```

如已使用 `@serpens-app/plugin-desktop`，可直接从中导入同一 `updater`。如需使用本地包，可从 Serpens 仓库构建 wheel。

```text
uv build --wheel --out-dir .artifacts/wheels plugins/updater
```

在已运行 `uv sync` 的应用目录安装插件。将以下路径替换为 wheel 的实际路径。纯 Python 项目从 `src-serpens/` 运行 `uv run --no-sync serpens plugin add` 并传入同一 wheel。[插件安装与权限](plugins.md#通过-cli-安装)

```text
npm run serpens -- plugin add "/path/to/serpens_updater-0.1.2-py3-none-any.whl"
```

安装命令更新应用的 uv 依赖和锁文件，并在 `serpens.toml` 中启用插件。

```toml
[plugins.updater]
distribution = "serpens-updater"
enabled = true
```

在应用根目录添加 `updater.toml`。将 `public_key` 替换成随应用分发的 Ed25519 公钥。按列表顺序尝试端点，首个通过签名及应用身份校验的清单决定更新结果。

```toml
endpoints = ["https://github.com/OWNER/APP/releases/latest/download/latest.json"]
public_key = "替换为 keygen 输出的 Base64 公钥"
channel = "stable"
interval_seconds = 3600
auto_download = false
max_retries = 2
request_timeout_seconds = 10
manifest_timeout_seconds = 30
download_timeout_seconds = 1200
package_check_timeout_seconds = 10
```

最后四项为可选的超时秒数，均接受 1 至 86400 的整数。`request_timeout_seconds` 限制单次网络操作。`manifest_timeout_seconds` 是一次检查的总时限，所有镜像共用。`download_timeout_seconds` 是一次下载及校验的总时限。两项总时限均包括连接、重定向、读取和退避重试。`package_check_timeout_seconds` 用于 Ubuntu 的 Debian 包身份检查。等待旧应用退出的时间由 [serpens.toml](configuration.md) 中的 `build.update_exit_timeout_ms` 控制。

`max_retries` 接受 0 至 5 的整数，默认额外重试两次，分别等待 1、2 秒。检查时先依次尝试所有镜像，下一轮只重试暂时失败的端点。若应用已有自己的重试逻辑，可设置 `max_retries = 0`，避免重复重试。前端的 `timeoutMs` 是独立的 IPC 时限，建议略长于相应的后端总时限。`check` 和 `download` 都接受 `{ timeoutMs, signal }`。

后台轮询由 Python 启动。通过窗口能力表分别授予状态查询和主动检查、下载、安装权限。下面的规则仅授予 `main` 窗口操作 `stable` 通道。

```toml
[[capabilities]]
windows = ["main"]
platforms = ["windows", "linux", "macos"]
origin = "app"

[[capabilities.grants]]
permission = "updater:check"
allow = ["stable"]

[[capabilities.grants]]
permission = "updater:download"
allow = ["stable"]

[[capabilities.grants]]
permission = "updater:install"
allow = ["stable"]
```

使用应用现有的 Bridge 实例调用更新命令。在确认按钮回调中先保存应用状态，然后请求安装。

```javascript
const channel = "stable";
const unsubscribe = await bridge.listen("updater.changed", { channel }, showUpdate);
const status = await bridge.invoke("updater.status", { channel });
showUpdate(status); // 应用定义的渲染函数。视图销毁时调用 unsubscribe()。
// 也可以用 updater.check 触发即时检查。
const ready = await bridge.invoke("updater.download", { channel }, { timeoutMs: 1_210_000 });
if (ready.state === "ready") {
  // 用户确认并完成保存后调用。
  await bridge.invoke("updater.install", { channel, version: ready.version }, { timeoutMs: 30_000 });
}
```

`updater.status` 读取最近状态。`checking`、`available`、`downloading`、`ready`、`up_to_date`、`installing` 和 `error` 可用于界面提示。`busy` 表示后台轮询或另一窗口正在执行更新操作，可以稍后再读状态。将发行说明作为文本渲染。安装请求提交后应用会退出，页面可在收到 Promise 结果前关闭。安装命令需要与已下载文件关联的版本。

## 进度、恢复和错误诊断

从插件 0.1.1 起，命令返回值、`updater.status` 快照和 `updater.changed` 事件共用以下字段。新版 TypeScript 客户端把新增字段声明为可选，以兼容旧版后端。页面重新打开时先订阅再读取快照，无需读取暂存文件。

| 字段 | 用途 |
| --- | --- |
| `downloadedBytes`、`totalBytes` | 已写入的字节数和签名清单中的总大小。总大小为 0 或缺失时显示不确定进度。下载时每块数据更新快照，普通进度事件间隔约 200 毫秒，阶段变化立即通知 |
| `stage` | `check`、`verify_manifest`、`download`、`retry`、`verify_download`、`install` 或空字符串。文件校验期间仍为 `downloading`，只有 `state === "ready"` 才能发起安装 |
| `error`、`reason` | 原有错误码和细分原因。正常状态下为空字符串，退避期间 `reason` 描述上次失败 |
| `httpStatus`、`retryable` | HTTP 错误状态码，没有时为 0。`retryable` 表示故障可能是暂时的，最终返回错误时本次自动重试已结束 |

```ts
import { updater, type UpdateResult } from "@serpens-app/plugin-updater"

function showUpdate(s: UpdateResult) {
  if (s.state === "ready") return console.log("安装包已通过校验")
  if (s.state === "error") return console.log(s.error, s.reason, s.httpStatus)
  if (s.stage === "verify_download") return console.log("正在校验安装包")
  if (s.stage === "retry") return console.log("等待重试", s.reason)
  if (s.state === "downloading" && s.totalBytes && s.downloadedBytes != null) {
    console.log(s.downloadedBytes, "/", s.totalBytes)
  }
}

const stop = await updater.onChange("stable", showUpdate)
showUpdate(await updater.status("stable"))
// 视图销毁时调用 await stop()
```

- `feed_unavailable` 和 `download_failed` 都可能来自 `network`、`timeout`、`tls` 或 `http`。连接中断、TLS 提前结束以及 HTTP 408、429、500、502、503、504 可重试。证书校验失败、无效地址（`invalid_url`）、清单格式或身份错误（`manifest`）、验签失败（`signature`）和本地文件错误（`disk`）不会自动重试。网络日志仅记录请求主机和异常类型。
- `invalid_download` 的 `truncated` 表示响应提前结束，可重试。`invalid_range`、`size_mismatch`、`digest_mismatch` 分别表示续传范围错误、长度不符和 SHA-256 不符。插件会丢弃这些无效文件并停止重试。
- 暂时性失败后，同一更新器实例可在自动或手动重试时继续下载。插件只复用当前签名目标对应的暂存文件。HTTP 206 的范围必须从已写入位置开始，并与签名大小匹配。服务端返回完整的 HTTP 200 响应时从头写入。切换版本或目标文件、取消下载、关闭应用会清理暂存文件。插件不跨进程恢复。下载后和安装交接前都会重新校验完整文件。

## 签名和发布

在发行端生成密钥，将私钥保存在应用源码、安装包、GitHub 资产和自托管站点之外。将输出的公钥填入 `updater.toml`，在启用更新的首个安装版本中随应用分发。

```text
uv run --no-sync python -m serpens_updater keygen --private-key ../serpens-update-key.pem
```

按[发行指南](release.md)在各目标平台构建产物，使用相同应用 ID 和递增的三段数字版本。签名清单绑定应用、通道、版本、发行说明及每种目标的下载地址、大小、SHA-256。目标格式为 `平台-架构-模式`，例如 `windows-x86_64-brownfield` 或 `linux-x86_64-isolation`。为每个准备上线的产物添加一个 `--artifact` 参数。命令可在安装了插件 wheel 的发行环境中运行。

```text
uv run --no-sync python -m serpens_updater sign --private-key ../serpens-update-key.pem --app my-notes --channel stable --version 1.2.0 --output latest.json --artifact windows-x86_64-brownfield my-notes-1.2.0-brownfield-setup.exe https://github.com/OWNER/APP/releases/download/v1.2.0/my-notes-1.2.0-brownfield-setup.exe --artifact linux-x86_64-brownfield my-notes-1.2.0-brownfield-amd64.deb https://github.com/OWNER/APP/releases/download/v1.2.0/my-notes-1.2.0-brownfield-amd64.deb
```

- **GitHub Releases** 将安装包和 `latest.json` 上传到同一个公开 Release。稳定通道用 `releases/latest/download/latest.json` 作为入口。给清单里的安装包使用带版本标签的 URL。[GitHub Release 资产](https://docs.github.com/en/rest/releases/assets)
- **自托管 HTTPS** 将产物上传到带版本的路径，再发布 `latest.json`，例如 `https://updates.example.com/stable/latest.json`。静态站点、对象存储或动态服务均可使用。清单和安装包的重定向需要保持 HTTPS。

客户端按数值比较当前三段版本，选择对应平台和 IPC 模式。清单缺目标或最新版本等于、低于当前版本时，应用维持当前版本。Ed25519 验证使用配置中的公钥。下载端点变化不会改变签名绑定的大小和哈希，安装交接前会再次核对文件。

## 安装行为

| 平台 | 安装流程 |
| --- | --- |
| Windows 11 x64 | 0.1.2 核对 HKCU 与 64 位 HKLM 的活动目录、版本和范围，兼容仅有 HKCU 记录的旧版。当前用户更新默认静默，全机更新使用交互提升。安装进程等待旧应用退出并再次核对活动目录。更新插件不代替用户接受新许可。详见[安装与升级](windows-installer.md#许可与升级) |
| Ubuntu 24.04 x86_64 | 使用系统 `pkexec` 和有认证代理的图形会话。插件核对 deb 的包名、版本、架构，用系统 `apt-get` 安装，随后重新启动应用。安装进程日志写入应用数据目录的 `updates/last-install.log` |
| macOS 开发预览 | 可写入的用户或系统 Applications 目录中的直接分发 .app，要求相同签名团队、应用标识、处理器架构和 IPC 模式 |

### macOS 签名更新

使用目标 `macos-arm64-brownfield`、`macos-arm64-isolation`、`macos-x86_64-brownfield` 或 `macos-x86_64-isolation`，将已签名并公证的单个应用目录打包为 `<app>-<version>-<mode>.app.zip`。归档应保留可执行位且不含符号链接。示例在产物目录执行。

```sh
zip -qr my-notes-1.2.0-brownfield.app.zip my-notes-1.2.0-brownfield.app
```

按前文方式签署清单。安装时先核对 Ed25519 签名和归档摘要，再核对新旧应用的元数据、Apple 代码签名、Team ID、Gatekeeper 及候选应用的 `--doctor`。同卷替换失败时尝试恢复旧目录。发现已有 `.previous` 备份则停止并保留现场。更新完成后由用户重新打开应用。此路径已测试归档、元数据和替换回滚，实际签名、公证及升级需在对应架构的 Mac 验证。

插件检测到 MSI、MSIX、RPM、Snap、Flatpak、AUR、AppImage、pkg 或普通目录包时返回 `disabled / managed_installation`，不启动轮询或自行安装。Ubuntu deb 保留通过系统包管理器执行的安装交接。前端也可以使用[桌面客户端](desktop-plugins.md)中的 `updater`。

开发模式可预览检查与下载。安装交接需要实际安装的应用。UI 和插件权限的背景见 [IPC 与权限边界](ipc-security.md)。设计参考了静态签名端点和退出后安装流程。[Tauri Updater](https://v2.tauri.app/plugin/updater/) · [Electron autoUpdater](https://www.electronjs.org/docs/latest/api/auto-updater/) · [Ubuntu pkexec](https://manpages.ubuntu.com/manpages/noble/man1/pkexec.1.html)
