# 自动更新

Serpens Updater 是独立 wheel。应用启动后立即检查更新，默认每小时检查一次。可启用后台下载，安装由应用在用户确认后发起。GitHub Releases 和自托管 HTTPS 使用相同的签名清单。

## 启用插件

在已执行 `uv sync` 的 Serpens 0.4.0 项目根目录安装 Python 插件与可选的 TypeScript 客户端。若 PyPI 尚未提供 `serpens-updater`，请按本节下方的本地 wheel 步骤安装后端。

```sh
npm run serpens -- plugin add serpens-updater
npm install @serpens-app/plugin-updater
```

纯 Python 项目可在 `src-serpens/` 运行 `uv run --no-sync serpens plugin add serpens-updater`。先完成下文的签名源和窗口权限配置，再从前端调用更新器。

```ts
import { updater } from "@serpens-app/plugin-updater"

const result = await updater.check("stable")
console.log(result.state, result.version)
```

如已使用 `@serpens-app/plugin-desktop`，可直接从中导入同一 `updater`。如需使用本地包，可从 Serpens 仓库构建 wheel。

```text
uv build --wheel --out-dir .artifacts/wheels plugins/updater
```

在已运行 `uv sync` 的应用目录安装插件。将以下路径替换为 wheel 的实际路径。纯 Python 项目从 `src-serpens/` 运行 `uv run --no-sync serpens plugin add` 并传入同一 wheel。[插件安装与权限](plugins.md#通过-cli-安装)

```text
npm run serpens -- plugin add "/path/to/serpens_updater-0.1.0-py3-none-any.whl"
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
request_timeout_seconds = 10
manifest_timeout_seconds = 30
download_timeout_seconds = 1200
package_check_timeout_seconds = 10
```

最后四项为可选的超时秒数，依次用于网络操作、读取清单、下载安装包和 Ubuntu 的 Debian 包身份检查。每项接受 1 至 86400 的整数。等待旧应用退出的时间由 [serpens.toml](configuration.md) 中的 `build.update_exit_timeout_ms` 控制。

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
| Windows 11 x64 | 开发版核对 HKCU 与 64 位 HKLM 的活动目录、版本和范围，兼容仅有 HKCU 记录的旧版。当前用户更新默认静默，全机更新使用交互提升。安装进程等待旧应用退出并再次核对活动目录。更新插件不代替用户接受新许可。详见[安装与升级](windows-installer.md#许可与升级) |
| Ubuntu 24.04 x86_64 | 使用系统 `pkexec` 和有认证代理的图形会话。插件核对 deb 的包名、版本、架构，用系统 `apt-get` 安装，随后重新启动应用。安装进程日志写入应用数据目录的 `updates/last-install.log` |
| macOS 开发预览 | 可写入的用户或系统 Applications 目录中的直接分发 .app，要求相同签名团队、应用标识、处理器架构和 IPC 模式 |

### macOS 签名更新

使用目标 `macos-arm64-brownfield`、`macos-arm64-isolation`、`macos-x86_64-brownfield` 或 `macos-x86_64-isolation`，将已签名并公证的单个应用目录打包为 `<app>-<version>-<mode>.app.zip`。归档应保留可执行位且不含符号链接。示例在产物目录执行。

```sh
zip -qr my-notes-1.2.0-brownfield.app.zip my-notes-1.2.0-brownfield.app
```

按前文方式签署清单。安装时先核对 Ed25519 签名和归档摘要，再核对新旧应用的元数据、Apple 代码签名、Team ID、Gatekeeper 及候选应用的 `--doctor`。同卷替换失败时尝试恢复旧目录。发现已有 `.previous` 备份则停止并保留现场。更新完成后由用户重新打开应用。此路径已测试归档、元数据和替换回滚，实际签名、公证及升级需在对应架构的 Mac 验证。

开发版检测到 MSI、MSIX、RPM、Snap、Flatpak、AUR、AppImage、pkg 或普通目录包时返回 `disabled / managed_installation`，不启动轮询或自行安装。Ubuntu deb 保留通过系统包管理器执行的安装交接。前端也可以使用[桌面客户端](desktop-plugins.md)中的 `updater`。

开发模式可预览检查与下载。安装交接需要实际安装的应用。UI 和插件权限的背景见 [IPC 与权限边界](ipc-security.md)。设计参考了静态签名端点和退出后安装流程。[Tauri Updater](https://v2.tauri.app/plugin/updater/) · [Electron autoUpdater](https://www.electronjs.org/docs/latest/api/auto-updater/) · [Ubuntu pkexec](https://manpages.ubuntu.com/manpages/noble/man1/pkexec.1.html)
