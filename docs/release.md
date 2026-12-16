# 构建、安装与验收

其他打包格式及卸载范围见[Windows 与构建工具](developer-tools.md)、[Linux 与 macOS 分发](platform-distribution.md)。下文 Windows 安装向导与 WebView2 引导指 NSIS。

开发者在目标平台用 uv 准备环境，先用实际桌面验证应用，再从同一环境构建。框架复制基础 CPython、标准库、已安装的 Python 包和原生扩展，连同应用代码、前端资源及插件元数据生成暂存目录。`manifest.json` 记录文件 SHA256、解释器版本、发行包清单、有效权限、IPC 模式与系统依赖。内容哈希用于核对构建产物。

## 从 0.4.x 升级

先将现有项目的修改和锁文件提交到自己的仓库。升级不需要重新生成模板。Vue 或 React 项目在前端根目录执行以下命令，原生 HTML 项目直接进入 `src-serpens/`。

```sh
npm install --save-exact @serpens-app/api@0.5.0
npm install --save-dev --save-exact @serpens-app/cli@0.5.0
cd src-serpens
```

在 `src-serpens/` 更新框架并同步编译工具。已经使用 updater 的项目还要执行注释中的插件升级命令。

```sh
uv add "serpens-desktop==0.5.0"
uv add --dev "cython>=3.1,<4" "setuptools>=75"
# uv add "serpens-updater>=0.1.2"
uv sync --locked
uv run --no-sync serpens doctor
```

需要应用内更新的项目在前端根目录更新已经使用的 `@serpens-app/plugin-updater` 或 `@serpens-app/plugin-desktop` 到 0.1.2。Python 插件负责 Windows 安装路径校验。升级前请保留原来的应用 ID 和安装范围，递增应用版本号，并先在测试机验证从旧安装到新版本的升级。

0.5.0 默认编译应用后端，包括未设置 `[build.python]` 的老项目。想先沿用源码打包时，可在 `serpens.toml` 中设置 `[build.python]` 的 `mode = "source"`。两种模式都会过滤测试目录和开发依赖。遇到运行时缺少模块时先检查清单，再将必需的包从 dev 组移入运行依赖，或按[配置说明](configuration.md#打包与系统组件)保留所需的测试资源。

## 构建前准备

**Serpens 0.5.0** 默认用 Cython 编译应用后端。开发机需要 uv、与项目解释器匹配的 CPython 头文件和 C 编译器。Windows 安装 Visual Studio Build Tools 的“使用 C++ 的桌面开发”工作负载，包含 MSVC x64 与 Windows SDK。macOS 安装 Xcode Command Line Tools。Ubuntu 见下方命令。应用用户无需安装编译工具。

Windows 11 x64 构建安装包需要 NSIS 编译器。安装到默认位置或加入 `PATH`，也可用 `SERPENS_MAKENSIS` 指向 `makensis.exe`。Serpens 的 Python 分发包随附官方 x64 WebView2 Loader，构建时会把它复制到应用包。高级场景可用 `SERPENS_WEBVIEW2_LOADER` 指向其他兼容的 Loader。[随包分发的 SDK](../src/serpens/host/webview2_sdk/README.md)

`serpens dev` 和 Windows 安装器先检测系统的 Evergreen Runtime。如果缺少 Runtime，两者从微软下载引导程序，核对微软数字签名后静默安装。普通用户运行时使用当前用户的安装权限。已装有 Runtime 的机器可离线安装和运行 Serpens 应用。完全离线的新机器可预装微软的 Evergreen 独立安装包。[WebView2 Runtime 分发](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution)

Ubuntu 24.04 x86_64 使用系统 CPython 3.12 与发行版的 GI 绑定。运行系统依赖安装命令，再到生成应用的 `src-serpens/` 或 Serpens 源码仓库根目录创建对应的 Python 环境。

```bash
sudo apt-get install build-essential python3-dev python3-gi gir1.2-gtk-4.0 gir1.2-webkit-6.0 dpkg
uv venv --python /usr/bin/python3 --system-site-packages
```

新应用首次通过 `uv sync` 同步依赖并生成 `uv.lock`，后续用 `uv sync --locked` 复现锁定的环境。Ubuntu 上如果 WebKitGTK 启动报告 `bwrap: setting up uid map: Permission denied`，可安装发行版的 `apparmor-profiles` 并用 `sudo apparmor_parser -r /usr/share/apparmor/extra-profiles/bwrap-userns-restrict` 加载 Bubblewrap 专用配置。

## 应用代码打包模式

0.5.0 引入原生编译，0.4.2 及更早版本按源码打包。开发调试始终使用项目源码。构建时 CLI 的 `--python-mode` 优先于 [serpens.toml 配置](configuration.md#打包与系统组件)，`--mode` 独立选择 IPC。

| Python 模式 | 应用目录中的文件 | 适用场景 |
| --- | --- | --- |
| `cython`（默认） | 每个应用模块生成一个与当前 CPython ABI 匹配的扩展，Windows 为 `.pyd`，Linux 和 macOS 为 `.so` | 避免直接交付应用的 `.py` 文件 |
| `source` | 保留筛选后的 `.py` 文件 | 调试发行包或使用依赖源文件的反射、动态加载工具 |

从 Vue 或 React 项目根目录构建原生扩展版，或在纯 Python 模板的 `src-serpens/` 中构建源码版。

```bash
npm run serpens -- build --format bundle --python-mode cython --mode isolation
uv run --no-sync serpens build --format bundle --python-mode source
```

0.5.0 的 Vue、React 和原生 HTML 模板在 `pyproject.toml` 的 dev 组声明 Cython 和 setuptools。在 `src-serpens/` 运行一次 `uv sync`，构建会使用项目环境中已同步的工具。默认打包会过滤仅用于开发的依赖。旧项目或执行过 `uv sync --no-dev` 的环境如果缺少兼容版本，构建会通过 uv 临时创建隔离环境，首次使用可能需要联网。已有项目可运行 `uv add --dev "cython>=3.1,<4" "setuptools>=75"` 并提交更新后的锁文件。

每个应用 `.py` 的相对路径应能映射到合法的模块名，包的 `__init__.py` 也会编译。额外的脚本、`.pyw`、`.pyx` 等非普通模块应通过 `build.exclude` 排除或使用源码模式。编译报错会中止构建，不会降级为源码。Windows 的 NSIS 安装包和 macOS 应用在两种模式下都要编译启动程序。Windows 和 Ubuntu 仅制作 `source` 目录包可以跳过 C 工具链。

### 检查和选择编译器

在前端项目根目录运行 `npm run serpens doctor`，或在 `src-serpens/` 运行 `uv run --no-sync serpens doctor`。查看 JSON 中的 `compiler.available`，探测成功时 `compiler.path` 显示程序路径，失败时 `compiler.error` 提示缺少的工具。编译器不可用时仍可开发和调试。

优先级为 `--compiler`、环境变量 `SERPENS_CC`、系统自动探测。选择只影响构建机。Windows 自动使用已初始化的 x64 开发者命令行，或通过 Visual Studio Installer 的 `vswhere.exe` 定位工具链。手动指定时可传 Visual Studio 安装目录、`vcvars64.bat` 或安装目录内的 x64 `cl.exe`。Cython 与 NSIS 启动程序会共用该工具链。以下示例中的目录请替换为本机路径。

```powershell
npm run serpens -- doctor --compiler "D:\Microsoft Visual Studio\2022\Community"
npm run serpens -- build --format bundle --compiler "D:\Microsoft Visual Studio\2022\Community"

# 当前 PowerShell 会话的后续构建复用该目录
$env:SERPENS_CC = 'D:\Microsoft Visual Studio\2022\Community'
npm run serpens build
```

Ubuntu 和 macOS 可传入 GCC 或 Clang 可执行文件。没有显式选择时会先检查系统 `CC`。在 Ubuntu 的 `src-serpens/` 中可运行以下命令。

```bash
uv run --no-sync serpens doctor --compiler /usr/bin/gcc
uv run --no-sync serpens build --format bundle --compiler /usr/bin/gcc
```

编译范围是应用后端。保留 CPython、框架、插件和依赖原有的运行文件，包内仍可见引导脚本 `launch.py`、库源码、前端资源与配置。原生扩展仍可被分析，字符串常量可能直接可读。不要在代码、前端或配置中存放发布凭据和服务端密钥。

### 核对发行包

1. 用 `uv sync --locked` 准备干净的项目环境。构建基于该环境中已安装的文件，按 `uv.lock` 排除仅由 dev 组引入的包。缺少可识别的锁图时保留已安装包，未在锁图中登记的额外包也会保留。
2. 先构建 `bundle`。检查 `manifest.json` 中 `python_build.mode`、`compiled_modules`、`sizes`、`distributions` 和 `files`。确认 `app/` 没有测试数据、凭据或多余模块，原生版没有应用源码。统计按目录给出文件数和未压缩字节数，清单本身不计入。
3. 用包内解释器运行 `-I -B launch.py --verify`。在应用自检中覆盖自己的异步命令、工作进程和资源读取。动态导入、依赖源文件的检查和 `__file__` 后缀判断需要特别验证。各目标平台须分别构建。

## 用本地产物验证安装入口

本节以 0.5.0 为例。本地创建项目时四份核心产物需要同版。公共注册表的使用方法见 [Quickstart](quickstart.md)。

从 Serpens 源码仓库根目录构建框架 wheel、三个 npm tarball 和测试用 notes 插件 wheel。

```bash
uv build --no-sources --wheel --out-dir .artifacts/distribution
uv build --wheel --out-dir .artifacts/distribution examples/plugins/notes
npm ci --prefix packages/api
npm test --prefix packages/api
npm pack ./packages/api --ignore-scripts --pack-destination .artifacts/distribution
npm pack ./packages/cli --ignore-scripts --pack-destination .artifacts/distribution
npm pack ./packages/create-serpens --ignore-scripts --pack-destination .artifacts/distribution
```

在源码仓库外的测试目录中创建应用。把下列命令中的绝对路径替换成刚生成的文件。通过本地脚手架 tarball 执行创建命令，同时为生成项目指定同批次的 CLI、API tarball 和 Python wheel。Ubuntu 用户在 `src-serpens/` 首次同步前执行 `uv venv --python /usr/bin/python3 --system-site-packages`。将 `vue` 改为 `react` 可验证另一种官方 Vite 模板。

```bash
npm exec --yes --package="/path/to/create-serpens-0.5.0.tgz" -- create-serpens my-app --template vue --npm-cli "/path/to/serpens-app-cli-0.5.0.tgz" --npm-api "/path/to/serpens-app-api-0.5.0.tgz" --framework-wheel "/path/to/serpens_desktop-0.5.0-py3-none-any.whl"
cd my-app
npm install
cd src-serpens
uv sync
cd ..
npm run serpens -- plugin add "/path/to/serpens_notes-0.1.0-py3-none-any.whl"
npm run serpens -- dev --verify
npm run serpens build
```

运行 `npm run serpens dev` 可以打开桌面窗口进行交互检查。`dev --verify` 会检查启动页图标加载、握手后收起、前端渲染、`app.ping` 回复及越权请求的拒绝结果。用 `npm run serpens doctor` 确认安装了 notes 插件，且主窗口仍只有模板授予的权限。使用 `npm run serpens -- dev --verify --mode isolation` 和 `npm run serpens -- build --mode isolation` 验收 Isolation。npm CLI 默认将应用产物输出到项目根目录的 `.artifacts/dist/`。

单独验证 Python wheel 时，先在测试 Python 环境用 pip 安装 wheel，再用安装后的 `serpens init` 创建 `vanilla` 项目。进入项目的 `src-serpens/` 运行 `uv sync`，再运行 `uv run --no-sync python -m serpens dev --verify` 和 `uv run --no-sync python -m serpens build`。[通过 pip 安装](development.md#通过-pip-安装)

## 构建笔记示例

对于笔记示例，按[笔记插件示例](development.md#笔记插件示例)将 notes wheel 安装到仓库的 uv 环境。要执行下面的安装包自检，还须在构建前安装 NumPy，并在测试项目的 `[plugins.notes]` 启用 `process_commands = ["notes.read"]`。Ubuntu CI 使用 NumPy 2.2.6，Windows 基线验收使用 2.3.5。普通应用按自己的依赖清单构建。

```text
uv run --locked python -m serpens doctor --project examples/notes
uv run --locked python -m serpens build --project examples/notes --mode brownfield --format bundle
```

若 doctor 的 `uncollected` 列出外部 editable 包或指向环境外的 .pth，应在当前环境安装可分发的 wheel 并复测。构建时优先使用单独的应用目录，构建器会复制该目录的内容。开发者应检查暂存包的文件清单，尤其是自带的数据文件。

## 产物与升级

| 格式 | 如何构建和运行 |
| --- | --- |
| bundle | 生成可搬移目录，默认在 `.artifacts/dist/`。Windows 用包内 `runtime/python.exe -I -B launch.py --doctor` 查看诊断 |
| installer | 在 Windows 将 `--format` 设为 `installer`。默认当前用户安装，向导提供目录、快捷方式和安装后启动选项。可配置[语言、许可确认与安装范围](windows-installer.md)。用相同应用 ID 和递增的三段版本构建升级包 |
| deb | 在 Ubuntu 将 `--format` 设为 `deb`。用 `sudo apt install ./文件名.deb` 安装。桌面入口或 `/usr/bin/<app.id>` 启动 `/opt/<app.id>` 下的私有解释器 |

Windows 首次安装默认创建开始菜单快捷方式，桌面快捷方式可按需选择。普通权限启动的交互安装默认勾选完成后启动应用。修复或升级会记住快捷方式选择。静默安装跳过向导和完成页，应用内更新沿用更新流程重启应用。

对每个平台分别以 `--mode brownfield` 和 `--mode isolation` 构建。可用 `--output` 指定产物目录。安装后用户数据默认在 Windows 的 `%LOCALAPPDATA%/<app.id>/desktop` 或 Ubuntu 的 `$XDG_DATA_HOME/<app.id>/desktop`（默认以 `~/.local/share` 为根）。安装版支持 `--doctor`，配置了 `app.verify` 的应用还能运行 `--verify --report 文件名`。这两个参数组合在笔记示例中会输出权限判定、插件、worker、NumPy 及清单哈希。

## 重跑验收

**Windows。** 从源码仓库根目录运行契约测试和两组 WebView2 回归。测试使用仓库随附的 Loader 和系统 Evergreen Runtime。

```powershell
uv run --locked pytest tests/contracts
uv run --locked pytest tests/e2e --desktop=windows --ipc-mode=brownfield --acceptance-report=.artifacts/windows-brownfield.jsonl
uv run --locked pytest tests/e2e --desktop=windows --ipc-mode=isolation --acceptance-report=.artifacts/windows-isolation.jsonl
```

准备两个版本的同模式笔记安装器后，用独立的测试账户运行以下驱动。此驱动需要该账户尚未安装 Serpens Notes，以便验证安装注册和卸载清理。

```powershell
./scripts/verify-windows-install.ps1 -Mode brownfield `
  -Installer .artifacts/dist/serpens-notes-0.1.0-brownfield-setup.exe `
  -UpgradeInstaller .artifacts/dist/serpens-notes-0.1.1-brownfield-setup.exe
```

将模式和两个包名同时改为 isolation 可复验另一组。驱动在含空格和中文的路径安装，清除开发 Python 的搜索路径与外部 Loader 配置，验证失败重装保护、升级保留用户数据以及卸载后的文件、快捷方式和注册表清理。[Windows 验收驱动](../scripts/verify-windows-install.ps1)

**Ubuntu。** 准备 `dbus-daemon weston xvfb xauth` 后，在同一开发环境运行以下命令。驱动分别使用 Weston 的 Wayland 会话和 Xvfb 的 X11 会话，检查 GTK 实际打开的显示后端。Bubblewrap 被 AppArmor 拒绝时，按本文的构建前准备配置环境。

```bash
for desktop in wayland x11; do
  for mode in brownfield isolation; do
    bash .github/scripts/run-ubuntu-desktop.sh "$desktop" \
      .venv/bin/python -m pytest tests/e2e -q --desktop="$desktop" --ipc-mode="$mode" \
      --acceptance-report=".artifacts/$desktop-$mode.jsonl" || exit 1
  done
done
```

GitHub Actions 在单独的构建任务中生成两个版本的 deb，然后在全新 runner 安装。Wayland 和 X11 使用对应模式的同一份包。安装和升级后的启动检查在独立网络命名空间内执行，并验证用户数据标记、私有解释器路径与实际 WebKitGTK 后端。[Ubuntu 工作流](../.github/workflows/ubuntu-acceptance.yml)

## 已验证的基线

下表对应提交 `d4bb199`。通过数按实际执行的用例统计。Brownfield 跳过四个 Isolation 专属用例，Ubuntu 另跳过一个 Win32 专属用例。

| 环境 | Brownfield 原生用例 | Isolation 原生用例 | 安装版 |
| --- | ---: | ---: | --- |
| Windows 11 x64 / WebView2 | 15 | 19 | 两种模式在开发机通过安装、升级、权限检查和卸载 |
| Ubuntu 24.04 / Wayland | 14 | 18 | 两种模式通过离线启动与升级 |
| Ubuntu 24.04 / X11 | 14 | 18 | 两种模式通过离线启动与升级 |

Ubuntu 的九个任务全部通过，运行页面提供原生 JSONL 报告、deb 及安装验证工件。[Ubuntu 验收记录](https://github.com/joker20020/serpens/actions/runs/48874812353)

**待验收项**为独立、干净的 Windows 11 x64 系统断网启动。复验时应在装有系统 WebView2 Runtime 的测试机上仅提供安装器、升级包和验收驱动，断开网络后运行两种模式，保留安装器哈希和安装、升级报告。Windows 开发机已验证的结果见上表。
