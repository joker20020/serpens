# 使用 Serpens 分发版开发应用

Serpens 发布到公共注册表后，可用 npm 创建 Vue 或 React 应用，也可从 PyPI 安装框架后创建纯 HTML 应用。

## 准备环境

- 安装 uv 和 Python 3.11 或更高版本。Ubuntu 24.04 使用系统 Python 3.12，以便加载发行版提供的 GI 绑定。
- 使用 Vue 或 React 时，安装 Node.js 24 和 npm。
- Windows 11 x64 需要 WebView2 Evergreen Runtime 和 x64 SDK Loader。从 NuGet 下载 `Microsoft.Web.WebView2`，将 `.nupkg` 作为 ZIP 解压，取出 `runtimes/win-x64/native/WebView2Loader.dll`。下列 PowerShell 命令为当前终端配置 Loader 路径，运行前将路径替换为实际文件。[WebView2 SDK](https://www.nuget.org/packages/Microsoft.Web.WebView2/) · [Evergreen Runtime](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution)

```powershell
$env:SERPENS_WEBVIEW2_LOADER = 'C:\path\to\WebView2Loader.dll'
```

Ubuntu 24.04 x86_64 在 Wayland 和 X11 上都需要 GTK 4 与 WebKitGTK 6.0。安装系统依赖后再创建应用。[平台依赖与打包工具](release.md#构建前准备)

```bash
sudo apt-get install python3-gi gir1.2-gtk-4.0 gir1.2-webkit-6.0
```

## 创建 Vue 或 React 应用

`npm create` 会取得已发布的脚手架。将 `vue` 改为 `react` 可使用 React 模板，两者都通过项目的 npm 依赖安装 Serpens CLI。

```bash
npm create serpens@latest my-app -- --template vue
cd my-app
npm install
cd src-serpens
```

如果使用 Ubuntu，在当前的 `src-serpens/` 目录为系统 Python 创建可见 GI 绑定的环境。

```bash
uv venv --python /usr/bin/python3 --system-site-packages
```

同步项目声明的 Python 依赖，然后回到前端根目录启动。

```bash
uv sync
cd ..
npm run serpens dev
```

在桌面窗口看到 Vite 的默认页面后，可以编辑 `src/App.vue` 或 `src/App.tsx`，以及 `src-serpens/app.py` 里的 Python 命令。重新运行 `npm run serpens dev`，CLI 会重新构建前端并打开桌面窗口。用浏览器开发前端时可运行 `npm run dev`。调用 Python 命令时使用桌面窗口。[命令调用与项目目录](development.md#从页面调用命令)

```bash
npm run serpens doctor
npm run serpens -- dev --mode isolation
npm run serpens build
```

这三条命令分别检查环境与权限、以 Isolation 模式启动、生成应用安装包。默认使用 Brownfield。打包前按平台安装 NSIS 或 `dpkg-deb`。[构建说明](release.md#构建前准备)

## 创建纯 Python 和 HTML 应用

从 PyPI 将 `serpens-desktop` 安装到独立的工具环境。若终端找不到 `serpens`，运行 `uv tool update-shell` 后重开终端。在已有的独立 Python 环境中，也可用 `python -m pip install serpens-desktop` 安装同一个发行包。

```bash
uv tool install serpens-desktop
serpens init my-app --template vanilla
cd my-app/src-serpens
```

Ubuntu 用户先在当前目录运行 `uv venv --python /usr/bin/python3 --system-site-packages`。随后同步并从应用环境启动。

```bash
uv sync
uv run --no-sync serpens dev
```

编辑 `app.py` 与对应模式的 `brownfield/index.html` 或 `isolation/index.html`，再运行 `dev` 查看效果。CLI 也提供 `doctor` 和 `build`。应用依赖由 `pyproject.toml` 声明，把首次同步得到的 `uv.lock` 提交到应用仓库，其他开发者可以用 `uv sync --locked` 复现依赖。[应用开发](development.md)
