# 开发版工具链与分发

使用同批次的[本地 wheel 和 npm 包](release.md#用本地产物验证安装入口)。模板只提供源码、资源和依赖声明，到 `src-serpens` 执行 `uv sync`，项目根目录执行 `npm install`。标准项目结构参阅[应用开发](development.md)。发布版入门见 [Quickstart](quickstart.md)。

## 开发和构建

```sh
npm run serpens -- dev --hmr --mode isolation --devtools
npm run serpens -- icon ./logo.png --output ./src-serpens/icons
npm run serpens -- build --format bundle --output ./dist-desktop
```

`--hmr` 启动项目自己的 Vite，绑定 127.0.0.1，网页仍由应用的虚拟源引导。框架只在临时开发页面中允许该端口的资源与 WebSocket，退出时关闭服务并清理快照。组件可热更新，改动 Python、配置或入口 HTML 后应重启。仅在可信项目中使用。开发调试选项不会存入生产配置。打包会重新构建静态页面。纯 HTML 项目可在 `src-serpens` 执行 `uv run serpens dev --verify`、`uv run serpens icon ../logo.png --output icons`。端到端自动化见[测试 SDK](testing-sdk.md)。

图标命令接受 PNG、JPEG、WebP 或 ICO，每边最多 4096 像素，等比留透明边，生成 11 个 PNG 尺寸及 ICO、ICNS。将 `[app.icon]` 的 `windows` 和 `linux` 指向相应文件。生成目录不会自动替换应用配置。

```toml
[build]
before_build = ["{python}", "tools/prepare.py"]
after_build = ["{python}", "tools/check.py"]
resources = ["assets/logo.png"]
external_bins = ["tools/helper.exe"]
```

路径相对 `src-serpens`，示例文件由应用提供。钩子逐项传递参数，不展开 shell 语法。`{python}` 作为首项时使用项目解释器。npm 前端构建先于后端钩子。环境变量 `SERPENS_FORMAT`、`SERPENS_MODE` 指明目标，`SERPENS_OUTPUT` 在前置钩子中为输出目录，在后置钩子中为已生成的产物路径。非零退出使构建命令失败，后置失败可能已有产物。构建会检查文件存在性和暂存结果。Unix 外部程序需要可执行权限。使用 [IPC 资源规则](ipc-resources.md)限制前端访问。

## Windows 11 x64

| 格式 | 工具与运行时 | 安装、升级与限制 |
| --- | --- | --- |
| `installer` | NSIS，携带 CPython，首次运行前检查 WebView2 | [安装向导](windows-installer.md)支持中英文、许可、范围、快捷方式、关联、协议和通知。支持安装器升级 |
| `msi` | WiX v5 的 wix.exe，设置 `SERPENS_WIX` 或 PATH | 当前用户默认，显式 perMachine 为全机，both 以当前用户构建。按身份及范围维护 UpgradeCode，Windows Installer 管理升级。开始菜单、文件及协议注册。需预装 WebView2 |
| `msix` | Windows SDK MakeAppx，设置 `SERPENS_MAKEAPPX` 或 PATH 及 `SERPENS_MSIX_PUBLISHER` 证书主题，按需设置 `SERPENS_MSIX_IDENTITY` | Windows 包管理，声明文件和协议。需预装 WebView2，暂不支持通知插件。部署需要受信签名，商店身份和审核另行处理 |
| `bundle` | 目录包，需预装 WebView2 | 不登记系统级入口。由应用作者管理替换和删除 |

MSI、MSIX 不提供 NSIS 的许可确认页，要求交互同意时构建会停止。不要将同一应用的多种安装渠道混装至同一身份或目录。MSI、MSIX 由各自部署机制管理。可选签名使用系统证书库的 `SERPENS_SIGN_THUMBPRINT`、`SERPENS_SIGNTOOL` 和可选 HTTPS 时间戳地址 `SERPENS_TIMESTAMP_URL`。签名后执行本地验证。未提供证书时生成未签名包。证书和发布配置不入库。其他平台参阅 [Linux 与 macOS 分发](platform-distribution.md)。

## 卸载清理

退出应用后卸载。NSIS 当前用户卸载核对注册表中的活动安装，清理所属启动项、通知组、临时激活记录和指定 WebView2 缓存。MSI 当前用户卸载也请求清理，重大升级跳过该步骤。若单实例锁仍被占用，保留数据待后续处理。不会遍历其他用户目录、跟随链接、抹除 Cookie、站点本地存储、设置、日志或用户文档。

机器级安装和系统包不能自动替每个账户清理。删除应用前，可作为相应账户给已安装启动器传入 `--serpens-uninstall-cleanup`。只清缓存并保留自启动项时使用 `--serpens-clean-cache`。系统卸载器负责它登记的快捷方式和入口。
