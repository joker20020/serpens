# 跨平台应用目录

开发版还支持 macOS 目录解析。新增 `serpens:path-resolve` 作用域包括 `app-local-data`、`app-log`、`cache`、`config`、`data`、`executable`、`fonts`、`home`、`local-data`、`pictures`、`public`、`resources`、`runtime`、`templates`、`temp`。名称映射见 [Python](../src/serpens/paths.py) 与 [TypeScript](../packages/api/src/path.ts)。路径运算及资源解析需要[单独授权](ipc-resources.md)。

Serpens 为 Windows 11 和 Ubuntu 24.04 提供应用数据、配置、缓存、桌面、文档、下载、音乐和视频目录。应用目录以 `serpens.toml` 的 `app.id` 区分，个人目录使用当前用户的系统设置。接口返回路径，由应用决定何时创建目录或读写文件。[Tauri Path API](https://v2.tauri.app/reference/javascript/api/namespacepath/)

| 目录 | IPC 作用域 | Windows | Ubuntu |
| --- | --- | --- | --- |
| 应用数据 | `app-data` | `%APPDATA%/<app.id>` | `$XDG_DATA_HOME/<app.id>`，默认 `~/.local/share/<app.id>` |
| 应用配置 | `app-config` | `%APPDATA%/<app.id>` | `$XDG_CONFIG_HOME/<app.id>`，默认 `~/.config/<app.id>` |
| 应用缓存 | `app-cache` | `%LOCALAPPDATA%/<app.id>/cache` | `$XDG_CACHE_HOME/<app.id>`，默认 `~/.cache/<app.id>` |
| 桌面 | `desktop` | Windows 桌面目录 | `XDG_DESKTOP_DIR`，默认 `~/Desktop` |
| 文档 | `documents` | Windows 文档目录 | `XDG_DOCUMENTS_DIR`，默认 `~/Documents` |
| 下载 | `downloads` | Windows 下载目录 | `XDG_DOWNLOAD_DIR`，默认 `~/Downloads` |
| 音乐 | `music` | Windows 音乐目录 | `XDG_MUSIC_DIR`，默认 `~/Music` |
| 视频 | `videos` | Windows 视频目录 | `XDG_VIDEOS_DIR`，默认 `~/Videos` |

Windows 通过 Known Folders 识别 OneDrive 等重定向路径。Ubuntu 从 `$XDG_CONFIG_HOME/user-dirs.dirs` 读取个人目录配置，默认在 `~/.config` 下查找。若配置用 `$HOME` 指向主目录来关闭某个个人目录，Python 调用会抛出 `FileNotFoundError`，前端收到 `null`。开发与安装后使用同一应用 ID 时，应用目录映射相同。WebView 的用户数据目录由宿主独立管理。[Windows Known Folders](https://learn.microsoft.com/windows/win32/shell/known-folders) · [XDG Base Directory](https://specifications.freedesktop.org/basedir/) · [XDG 用户目录](https://wiki.freedesktop.org/Software/xdg-user-dirs/)

开发版另在 macOS 上通过 Foundation 解析目录。应用数据和配置使用 Application Support，缓存使用 Caches，均按应用 ID 分目录。视频目录对应 Movies。macOS 集成状态见[平台对照](tauri-parity.md)。

## Python 后端

使用 `AppPaths` 可直接获得 `pathlib.Path`。应用加载后，`app.paths` 会使用配置中的 `app.id`，可在命令处理函数里直接调用。独立脚本、插件或需要在应用工厂内使用目录时，可以显式传入同一个应用 ID。

```python
from serpens import AppPaths

paths = AppPaths("my-app")
database = paths.app_data_dir() / "notes.sqlite"
settings = paths.app_config_dir() / "settings.toml"
```

其余方法为 `app_cache_dir()`、`desktop_dir()`、`document_dir()`、`download_dir()`、`audio_dir()` 和 `video_dir()`。也可以用 `paths.resolve("downloads")` 查询表中的目录。

## 前端与权限

窗口默认没有目录查询授权。下面的能力配置在 Windows 和 Ubuntu 上授予 `main` 窗口查询应用数据和下载目录的权限。在应用的 `capabilities.toml` 中添加需要的范围，`deny` 优先于 `allow`。[IPC 与权限](ipc-security.md)

```toml
[[capabilities]]
windows = ["main"]
platforms = ["windows", "linux"]
origin = "app"

[[capabilities.grants]]
permission = "serpens:path-resolve"
allow = ["app-data", "downloads"]
```

使用 npm 时，可以导入具体函数，也可以从 `@serpens-app/api` 导入 `path` 命名空间。

```ts
import { appDataDir, downloadDir } from "@serpens-app/api/path";

const data = await appDataDir();
const downloads = await downloadDir();
```

新生成的前端模板提供 `window.serpens.path`。现有应用运行新版 Python 框架后，也可通过原有 `invoke()` 调用同一命令。

```javascript
const data = await window.serpens.path.appDataDir();
const downloads = await window.serpens.invoke("serpens.path.resolve", {
  directory: "downloads",
});
```

其余前端方法为 `appConfigDir()`、`appCacheDir()`、`desktopDir()`、`documentDir()`、`downloadDir()`、`audioDir()` 和 `videoDir()`。未获授权的窗口或目录返回 `PERMISSION_DENIED`，Brownfield 和 Isolation 使用同一权限规则。`serpens:path-resolve` 专用于目录查询，自定义命令和事件应声明自己的权限。`serpens.path.resolve` 只接受表中列出的 `directory`，成功时返回路径字符串或 `null`。读取、创建或修改文件须由应用自己的后端命令另行授权。
