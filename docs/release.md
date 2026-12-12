# 构建、安装与验收

开发者在目标平台用 uv 准备环境，先用实际桌面验证应用，再从同一环境构建。框架复制基础 CPython、标准库、已安装的 Python 包和原生扩展，连同应用代码、前端资源及插件元数据生成暂存目录。`manifest.json` 记录文件 SHA256、解释器版本、发行包清单、有效权限、IPC 模式与系统依赖。内容哈希用于核对构建产物。

## 构建前准备

Windows 11 x64 构建安装包需要 NSIS 编译器。安装到默认位置或加入 `PATH`，也可用 `SERPENS_MAKENSIS` 指向 `makensis.exe`。Serpens 的 Python 分发包随附官方 x64 WebView2 Loader，构建时会把它复制到应用包。高级场景可用 `SERPENS_WEBVIEW2_LOADER` 指向其他兼容的 Loader。[随包分发的 SDK](../src/serpens/host/webview2_sdk/README.md)

`serpens dev` 和 Windows 安装器先检测系统的 Evergreen Runtime。如果缺少 Runtime，两者从微软下载引导程序，核对微软数字签名后静默安装。普通用户运行时使用当前用户的安装权限。已装有 Runtime 的机器可离线安装和运行 Serpens 应用。完全离线的新机器可预装微软的 Evergreen 独立安装包。[WebView2 Runtime 分发](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution)

Ubuntu 24.04 x86_64 使用系统 CPython 3.12 与发行版的 GI 绑定。运行系统依赖安装命令，再到生成应用的 `src-serpens/` 或 Serpens 源码仓库根目录创建对应的 Python 环境。

```bash
sudo apt-get install python3-gi gir1.2-gtk-4.0 gir1.2-webkit-6.0 dpkg
uv venv --python /usr/bin/python3 --system-site-packages
```

新应用首次通过 `uv sync` 同步依赖并生成 `uv.lock`，后续用 `uv sync --locked` 复现锁定的环境。Ubuntu 上如果 WebKitGTK 启动报告 `bwrap: setting up uid map: Permission denied`，可安装发行版的 `apparmor-profiles` 并用 `sudo apparmor_parser -r /usr/share/apparmor/extra-profiles/bwrap-userns-restrict` 加载 Bubblewrap 专用配置。

## 发布框架到 PyPI 和 npm

发布脚本需要 uv、Python 3.11 或更高版本，以及 Node.js 和 npm。它校验 `pyproject.toml`、`packages/cli/package.json` 和 `packages/create-serpens/package.json` 使用同一个三段式发行版本，再按 `serpens-desktop`、`@serpens-app/cli` 和 `create-serpens` 的顺序上传。首次发布需要 PyPI token 对项目的创建或发布权限，以及对应 npm 包名和作用域权限。[uv 发布文档](https://docs.astral.sh/uv/guides/package/#publishing-your-package) · [npm 公开作用域包](https://docs.npmjs.com/creating-and-publishing-scoped-public-packages/)

### 首次设置 npm 作用域

`@serpens-app/cli` 发布在 `@serpens-app` 作用域下。如果你的 npm 用户名是 `serpens-app`，可用该账户直接发布。使用其他用户名时，在 npm 官网通过 **Add an Organization** 创建 `serpens-app`，选择 **Unlimited public packages** 免费方案。如果组织已存在，请由组织所有者授予你的 npm 账号发布权限。[npm 创建组织](https://docs.npmjs.com/creating-an-organization/) · [npm 作用域规则](https://docs.npmjs.com/about-scopes/)

通过 `npm login --registry https://registry.npmjs.org` 登录具有发布权限的账户，并用 `npm whoami --registry https://registry.npmjs.org` 核对用户名。如果使用 `npm_token`，其授权范围需包含 `@serpens-app`，同时具备直接发布权限。`E404 Scope not found` 表示本次请求未找到可用的发布作用域，需要先核对组织和凭据的权限。[npm 发布验证](https://docs.npmjs.com/requiring-2fa-for-package-publishing-and-settings-modification/)

### 构建与上传

把 `scripts/release.example.toml` 复制为 `scripts/release.local.toml`，填入 PyPI API token。使用 npm 登录会话时，将 `npm_token` 留空。npm 自 2027 年 1 月起将停止用此类 token 直接发布，届时本地发布使用 `npm login` 和交互验证。凭据文件和本地 `.npmrc`、`.pypirc`、`.env` 已列入 Git 忽略规则。[npm token 政策](https://docs.npmjs.com/using-private-packages-in-a-ci-cd-workflow/)

从仓库根目录执行。第一条命令只构建产物，第二条命令构建并上传。两条命令默认写入 `.artifacts/release/<版本>/`，如果你依次执行两条命令，请用 `--from-dir` 发布第一步已构建的产物。

```bash
uv run --no-project --python ">=3.11" python scripts/release.py
uv run --no-project --python ">=3.11" python scripts/release.py --publish
```

已有构建产物或上传中途失败时，使用 `--from-dir` 指向实际版本目录。脚本核对 `SHA256SUMS`，跳过注册表中内容完全一致的版本，同版本内容不同会报错。`--out-dir` 可为新构建指定一个尚未存在的输出目录。

```bash
uv run --no-project --python ">=3.11" python scripts/release.py --publish --from-dir .artifacts/release/0.1.0
```

完成发布后，可按 Quickstart 安装分发版并创建应用。[分发版 Quickstart](quickstart.md)

## 用本地产物验证安装入口

从 Serpens 源码仓库根目录构建框架 wheel、两个 npm tarball 和测试用 notes 插件 wheel。

```bash
uv run --no-project --python ">=3.11" python scripts/release.py --out-dir .artifacts/distribution
uv build --wheel --out-dir .artifacts/distribution examples/plugins/notes
```

在源码仓库外的测试目录中创建应用。把下列命令中的绝对路径替换成刚生成的文件。通过本地脚手架 tarball 执行创建命令，同时为生成项目指定同批次的 CLI tarball 和 Python wheel。Ubuntu 用户在 `src-serpens/` 首次同步前执行 `uv venv --python /usr/bin/python3 --system-site-packages`。将 `vue` 改为 `react` 可验证另一种官方 Vite 模板。

```bash
npm exec --yes --package="/path/to/create-serpens-0.1.0.tgz" -- create-serpens my-app --template vue --npm-cli "/path/to/serpens-app-cli-0.1.0.tgz" --framework-wheel "/path/to/serpens_desktop-0.1.0-py3-none-any.whl"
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
| installer | 在 Windows 将 `--format` 设为 `installer`。每用户安装，开始菜单启动包内 Python。用相同应用 ID 和递增的三段版本构建升级包 |
| deb | 在 Ubuntu 将 `--format` 设为 `deb`。用 `sudo apt install ./文件名.deb` 安装。桌面入口或 `/usr/bin/<app.id>` 启动 `/opt/<app.id>` 下的私有解释器 |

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
