# Linux 与 macOS 分发

本页适用于 Serpens 开发版。使用项目的 uv 环境打包，先安装全部运行期依赖，再生成前端产物。框架不会在用户机器上下载 Python 包。构建机必须使用目标系统和相同的 CPU 架构。下表描述构建路径与限制，[验收范围](#验收范围)单独列出。

## 选择产物

从含有 `serpens.toml` 的 `src-serpens` 目录执行。前端为 Vue 或 React 时，先在应用根目录按[入门指南](quickstart.md)构建页面。

```sh
uv sync
uv run serpens doctor
uv run serpens build --mode brownfield --format deb --output ../dist-linux
uv run serpens build --mode isolation --format deb --output ../dist-linux
```

| 格式 | 构建环境和产物 | 安装与更新 |
| --- | --- | --- |
| `deb` | Ubuntu 24.04 x86_64，系统 CPython 3.12、GI、GTK 4、WebKitGTK 6、dpkg-deb | apt 或 dpkg 管理系统级安装、升级和卸载 |
| `appimage` | 需要 `appimagetool` 和 PNG 图标，生成包含 AppRun 的 AppImage | 用户保存并替换单文件，桌面集成依赖额外工具 |
| `rpm` | 需要 `rpmbuild`。在目标发行版核实 GTK、WebKitGTK 和 Python GI 的包名与 ABI | 系统 RPM 包管理器 |
| `flatpak` | 需要 Flatpak 与匹配的 GNOME SDK、Platform，设置 `SERPENS_FLATPAK_BRANCH` 为安装的数字分支 | 使用 `flatpak install --user` 或系统级安装。由 Flatpak 管理更新 |
| `snap` | 需要 `snap pack` 和 PNG 图标，生成 core24 classic 包，依赖宿主桌面库 | snapd 管理。classic 不具备 strict 隔离，进入商店需要另行审核 |
| `aur` | 生成本地 PKGBUILD、tar.gz 与配方内的 SHA-256 校验值 | 先在匹配的 Arch 环境用 `makepkg` 验证，安装与升级交给 pacman。不会上传 AUR |
| `app` | macOS 的 Xcode Command Line Tools、uv 独立 CPython、PyObjC，生成可移动的 `.app` | 可放入 `~/Applications` 或 `/Applications`，更新前检查权限。应用内更新限制见[更新插件](updater.md) |
| `dmg` | 在上述环境用 hdiutil 创建包含应用的只读磁盘映像 | 复制到目标 Applications 目录，升级时替换应用 |
| `pkg` | 使用 pkgbuild 和 productbuild，支持许可页 | 系统级安装到 `/Applications`，通过新版签名包升级 |
| `mas` | 提供 Mac App Store 身份和沙箱描述，生成 `.mas.pkg` | 仅生成待验证的本地提交件。上传、审核、商店安装及更新需另行验证 |

### Linux 构建前提

Ubuntu 环境使用系统 CPython，与系统 GI 扩展保持一致。初次为项目创建环境时，在 `src-serpens` 中执行以下命令。已有正确的虚拟环境可以跳过创建步骤。

```sh
sudo apt-get install python3-gi gir1.2-gtk-4.0 gir1.2-webkit-6.0 dpkg
uv venv --python /usr/bin/python3 --system-site-packages
uv sync --python /usr/bin/python3
```

支持的 Linux 解释器为 3.12 x86_64。RPM、AUR 和 Flatpak 需要目标发行版或运行时提供与打包解释器兼容的 GI 扩展和系统库。若系统的 GI 使用其他 Python ABI，请在构建环境安装可随应用分发的相应绑定。Flatpak 还要有至少三段的反向域名 `app.identifier` 和 PNG 图标。构建过程先尝试在构建沙箱中运行 `--doctor`，检测失败会中止。默认仅请求 Wayland、备用 X11、IPC 和图形设备权限，不会授予整个宿主文件系统的访问权。自定义 MIME、网络、通知、托盘和文件访问仍受各格式的导出和沙箱规则限制。

### macOS 构建与签名

```sh
UV_MANAGED_PYTHON=1 uv sync --python 3.12
uv run serpens build --format app --output ../dist-mac
```

构建要求独立 CPython 提供 `libpythonX.Y.dylib` 和头文件。系统框架版解释器不适用。构建器编译一个很小的 LaunchServices 原生入口，使用 PyConfig 从应用包初始化解释器。Python 框架、项目、插件、资源与构建清单位于 `Contents/Resources/serpens`，工作进程使用该目录下的 `runtime/bin/python3`。配置 `app.icon.linux` 时，构建器用该 PNG 生成 ICNS。

- 本地开发默认 ad-hoc 签名。构建器依次签名动态库、解释器和应用，运行 `codesign --verify --strict` 与 `--doctor`。这些检查不能替代 Gatekeeper、公证或干净系统测试。
- 通过 Keychain 提供签名身份。将 `SERPENS_MAC_SIGN_IDENTITY` 设为本机应用签名身份，pkg 另设 `SERPENS_MAC_INSTALLER_IDENTITY`。只在确认允许提交给 Apple 公证服务时设置 `SERPENS_MAC_NOTARY_PROFILE`。构建器随后调用 `notarytool submit --wait`、`stapler staple` 与 `stapler validate`。
- `mas` 需要两个商店签名身份，不能同时启用 Developer ID 公证。将 `SERPENS_MAC_STORE_PROFILE` 和 `SERPENS_MAC_STORE_ENTITLEMENTS` 指向项目目录外的配置描述文件和应用权利 plist。要求应用标识匹配团队与 Bundle ID、开启 App Sandbox 并关闭调试权限。随附解释器继承沙箱。实际可访问的目录、网络、子进程和第三方原生库需在签名机器上核实。禁止将密钥、描述文件、凭据或本地发布配置放进应用源目录。

## 本地化、许可证与激活

合并到已有配置。请用实际文件名替换示例路径。文件和协议的声明、事件和窗口授权沿用[激活配置](activation.md)。

```toml
[build.localized_names]
zh-CN = "示例笔记"
en-US = "Example Notes"

[build.license]
default = "licenses/terms.txt"
localized = { zh-CN = "licenses/zh-CN.txt" }
require_acceptance = true
```

- deb 写入本地化桌面名、`/usr/share/doc/<app.id>/copyright`、MIME XML 和 `x-scheme-handler`。系统包触发器更新数据库。声明入口只提供可选处理器，用户仍可选择默认应用。桌面入口通过 `%U` 传入本地文件 URI 或已声明链接。远程文件 URI、未声明的协议主机或路径会被拒绝。
- macOS 写入 Info.plist 文档类型和 URL 类型、本地化 InfoPlist.strings 与 License.txt。Finder 和 LaunchServices 的打开事件由 AppKit 委托处理。
- 要求接受许可时，Linux 和 macOS 的已打包应用在首个交互启动时弹出许可文本，拒绝后返回退出码 13。按当前用户保存所选文本的摘要，内容改变会再次询问。pkg 还包含安装期确认页，系统管理员完成安装后各使用者仍须分别确认。诊断和验证命令不会代表用户接受。
- 开启 `app.activation.single_instance` 后，Serpens 在同用户、同桌面会话内用进程锁和有界队列投递事件。调用方的 URL 或文件名不作为维护命令解析。仍须给目标窗口授予相应的事件权限。通知和快捷键的系统限制见[通知插件](notifications.md)与[全局快捷键](global-shortcut.md)。

## 离线卸载与数据保留

先退出应用。在卸载包或删除应用文件前，使用原来的登录用户运行 `launcher --serpens-clean-cache`，将 `launcher` 换成实际启动程序。以 `app.id = "example-notes"` 为例，两种平台分别执行以下命令。

```sh
/usr/bin/example-notes --serpens-clean-cache
"/Applications/example-notes.app/Contents/MacOS/example-notes" --serpens-clean-cache
```

命令清理当前身份的激活队列、锁和通知票据，Linux 还清理默认 WebKit 网络缓存。未处理的通知点击会失效。不会跨账户遍历用户目录，不删除偏好、许可记录、Cookie、页面存储、用户文档或自定义配置目录。macOS 的 WKWebView 使用非持久化数据存储。若应用启用了登录启动，可改用 `--serpens-uninstall-cleanup` 同时清理当前用户对应的启动记录。卸载 deb 时再执行 `sudo apt purge example-notes`。便携应用删除其独立文件或应用包。系统包的入口由对应包管理器维护，用户手动设置的关联或快捷方式需在桌面设置中处理。

## 验收范围

- [平台契约测试](../tests/contracts/test_unix_distribution.py)检查本地化元数据、许可、文件与链接、快捷键、通知和分发边界。可在 Windows 执行可移植部分。
- [Ubuntu 工作流](../.github/workflows/ubuntu-acceptance.yml)分别覆盖 X11、Wayland 下两种 IPC 模式的原生测试，以及 deb 安装、升级、数据库、清理和卸载。Xvfb 与 Weston 不能代替实体桌面的用户授权操作。
- [macOS 工作流](../.github/workflows/macos-acceptance.yml)分别在 macOS 26 Intel 和 arm64 运行两种 IPC 模式、插件注册和已搬迁应用的验证。以实际运行记录中的系统和 CPU 架构为准。
- 原生结果以工作流和人工记录为准。编写工作流不代表测试通过。额外 Linux 格式、交互式许可、商店签名与公证、真实通知点击和 Wayland 门户授权仍需各自目标环境验收。
