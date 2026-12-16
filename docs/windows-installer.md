# Windows 安装器

本页描述 NSIS。MSI、MSIX、签名与[卸载后的缓存清理](developer-tools.md#卸载清理)见分发指南。

本页适用于 Serpens 0.5.0。使用 [NSIS](https://nsis.sourceforge.io/Docs/Chapter4.html) 3.11 和 MSVC x64、Windows SDK 在 Windows 11 x64 构建。请使用同版框架和 CLI。已有项目参见[从 0.4.x 升级](release.md#从-04x-升级)。

启用[通知插件](notifications.md)后，安装器也按所选范围管理应用通知身份、图标和点击激活协议。用户取消开始菜单快捷方式仍可接收通知。

## 安装目录与升级

0.5.0 在安装根目录提供带应用图标的 `<app.id>.exe`。开始菜单和桌面快捷方式指向这个入口。以下示例省略了版本目录名中由清单 SHA-256 生成的 16 位后缀的具体值。

```text
my-app/
├── my-app.exe
├── Uninstall.exe
└── versions/
    └── 1.2.3-<hash>/
        ├── app/
        ├── runtime/
        ├── tools/
        ├── launch.py
        └── manifest.json
```

根目录启动程序将参数转交给当前版本的私有解释器后退出。文件、协议和通知处理程序直接使用版本目录内的解释器，便于 Windows 获取窗口进程及退出码。自动化自检也应使用 `runtime\python.exe -I -B launch.py --verify` 等待结果。安装记录的 `BundleDirectory` 指向当前版本目录。

升级沿用原应用 ID、安装范围和安装位置，兼容从旧的 `payload-<hash>` 目录迁移。新版本解压并通过 WebView2 预检后才替换入口。注册失败时恢复原入口和注册信息，成功后清理不再被快捷方式引用的旧版本。卸载只清理托管内容，保留应用用户数据。启用了应用内更新的项目请同时安装[配套的 updater](updater.md#启用插件)。

## 配置双语安装

不加新配置时，安装器使用英文、当前用户范围和原有快捷方式选项，不展示许可页。以下示例提供简体中文、英文和两种安装范围。先在项目中放置应用自己的许可文本。

```text
src-serpens/
├── serpens.toml
└── licenses/
    ├── en.txt
    └── zh.txt
```

将以下表加入 `src-serpens/serpens.toml`。

```toml
[build.windows.installer]
languages = ["zh-CN", "en-US"]
default_language = "zh-CN"
show_language_selector = true
install_mode = "both"

[build.windows.installer.translations.zh-CN]
desktop = "在桌面创建快捷方式"
start = "在开始菜单创建快捷方式"

[build.license]
default = "licenses/en.txt"
localized = { "zh-CN" = "licenses/zh.txt" }
require_acceptance = true
version = "2026.1"
```

在前端项目根目录运行 `npm run serpens -- build --mode isolation`。纯 Python 项目在 `src-serpens` 下运行 `uv run --no-sync python -m serpens build --format installer --mode isolation`。将模式改成 `brownfield` 可构建另一版本。

### 选择语言

- `languages` 仅接受不重复的 `zh-CN` 和 `en-US`。省略默认语言时使用列表第一项。显式默认语言必须在列表中。
- `show_language_selector` 默认关闭。启用多个语言且打开此项后，交互安装会显示选择框。显式命令行语言、静默安装和应用内更新跳过选择框。
- 本次选择优先，其后依次使用上次成功安装保存的语言、Windows 界面语言和项目默认语言。卸载使用保存的语言。
- `translations` 可以覆盖已启用语言的 Serpens 文案。支持 `start`、`desktop`、`files`、`launch`、`scope`、`conflict`、`elevation`、`consent`、`shortcut_error`、`directory_error`、`runtime_error`、`extract_error`、`active_error` 和 `register_error`。未指定的项使用[内置翻译](../src/serpens/installer.py)。自定义文本使用非空单行，最多 300 个字符。覆盖 `scope` 时保留“是”代表当前用户、“否”代表所有用户的含义。系统对话框按钮由 Windows 本地化。

### 选择安装范围

| `install_mode` | 首次安装 | 注册表和快捷方式 |
| --- | --- | --- |
| `currentUser` | 默认安装到当前用户的 LocalAppData 下，可改目录 | HKCU，当前用户的开始菜单和桌面 |
| `perMachine` | 固定安装到 64 位 Program Files 下以应用 ID 命名的目录，需要管理员批准 | 64 位 HKLM，公共开始菜单和桌面 |
| `both` | 交互首装时询问，静默首装需要显式指定范围 | 使用实际选定的范围 |

安装器从普通权限启动。选择所有用户时通过系统提升对话框启动安装子进程，完成页的启动请求交还原进程执行。若直接从已提升的终端运行，安装器跳过自动启动。静默全机安装需要从已提升的部署进程运行。全机安装不接受自定义目标目录。应用数据仍各自保存在对应用户的目录。

修复和升级沿用原安装范围及快捷方式选择。应用的 `app.id` 需要保持稳定。切换范围前请先卸载旧版。安装器检查当前账户和系统安装记录，无法替其他账户迁移其个人安装。构建清单的 `installation.scope` 表示构建允许的范围，实际范围保存在对应卸载注册项的 `InstallScope`。该项同时保存 `InstallerLanguage`、`BundleDirectory`、`LicenseSHA256` 与 `LicenseVersion`。卸载不会删除应用的用户数据。

### 许可与升级

许可路径相对于 `src-serpens/`，必须位于项目内，内容为非空 UTF-8 文本。指定 `[build.license]` 时需要 `default`。未配置当前语言译文时使用默认文本。省略 `version` 时记录应用版本。省略 `require_acceptance` 或将其设为 `false` 时文件随应用打包，安装器不要求确认，也不记录用户已同意。

要求同意时，交互安装需要勾选确认。相同内容的修复或升级可复用已保存的同意记录。文本的任一字节改变都会产生不同的 SHA-256，旧摘要不再生效。静默安装仅接受当前语言对应的摘要。未同意时停止安装，原版本仍为活动版本。更新插件不会代替用户接受新条款。应用内更新遇到许可变化时需运行交互式安装器。详见[更新流程](updater.md)。

## 系统打开入口

如需用文件或链接启动应用，请配置[文件关联与自定义 URL 协议](activation.md)。关联按所选范围安装。若协议已被其他程序占用，安装器会停止注册并返回 3。升级前请保持 `app.id` 稳定。

## 静默部署示例

启用许可后构建会在 `*-setup.exe` 旁输出 `*-setup.licenses.json`，包含 `version`、`require_acceptance` 和每种语言的 `sha256`。先审阅对应版本的文本并确认接受，再使用审核通过的摘要。以下 PowerShell 示例从已审核的许可文件计算摘要并与安装包清单比较。将文件名、版本和路径换成实际值。

```powershell
$exe = (Resolve-Path '.artifacts/dist/demo-1.0.0-isolation-setup.exe').Path
$index = Get-Content ([IO.Path]::ChangeExtension($exe, '.licenses.json')) -Raw | ConvertFrom-Json
$digest = (Get-FileHash 'src-serpens/licenses/zh.txt' -Algorithm SHA256).Hash.ToLowerInvariant()
if ($index.version -ne '2026.1' -or $index.sha256.'zh-CN' -ne $digest) {
    throw '许可版本或正文与已审核的文件不一致'
}
$options = "/S /SERPENS-LANG=zh-CN /SERPENS-SCOPE=currentUser /SERPENS-ACCEPT-LICENSE=$digest"
$process = Start-Process -FilePath $exe -ArgumentList $options -WindowStyle Hidden -PassThru -Wait
if ($process.ExitCode -ne 0) { throw "安装失败，退出码 $($process.ExitCode)" }
```

如需指定当前用户目录，在参数字符串最后追加 ` /D=C:\Apps\示例 目录`。按 [NSIS 命令行约定](https://nsis.sourceforge.io/Docs/Chapter3.html#installerusage)，路径即使包含空格也不加引号，且 `/D=` 后面不能再放其他参数。

| 退出码 | 含义 |
| --- | --- |
| 0 | 成功 |
| 1 | 用户取消 |
| 2 | WebView2 检测或安装失败 |
| 3 | 目录冲突或写入安装记录失败 |
| 4 | 解压失败 |
| 5 | 更新进程等待、安装锁或活动版本校验失败 |
| 10 | 未支持或未启用的语言 |
| 11 | 范围无效，或双范围静默首装没有指定范围 |
| 12 | 范围冲突、包不允许该范围或卸载目标不匹配 |
| 13 | 需要确认当前许可 |
| 14 | 需要提升、提升被拒或未收到全机安装成功记录 |

## 验收

安装器编译测试需要设置 `SERPENS_MAKENSIS`。在仓库根目录运行以下命令，可额外启用[真实安装生命周期测试](../tests/contracts/test_installer_lifecycle.py)。测试使用随机应用 ID 和临时目录，会短暂创建当前用户安装记录和快捷方式，并在结束时卸载。此项以小型程序模拟 WebView2 预检结果，另用完整应用验证实际运行时。

```powershell
$env:SERPENS_MAKENSIS = 'C:\Program Files (x86)\NSIS\makensis.exe'
$env:SERPENS_TEST_INSTALL = '1'
uv run --locked python -m pytest tests/contracts/test_installer_options.py tests/contracts/test_installer_lifecycle.py tests/contracts/test_windows_update_scope.py
```

已验证 Windows 11 当前用户安装的双语选择、拒绝许可、修复、升级、失败回滚、卸载和两种 IPC 模式的完整应用自检。本机同时验证了范围冲突和非管理员静默拒绝。[Windows Server 2025 安装器 CI](https://github.com/joker20020/serpens/actions/runs/49332809358) 在临时管理员环境设置 `SERPENS_TEST_MACHINE_INSTALL=1`，已通过当前用户和全机两种范围的首装、修复、升级、失败回滚及卸载测试。该测试以小型程序模拟 WebView2 预检。Windows 11 上的 UAC 同意与拒绝、全机安装后的第二账户启动仍待交互验收。
