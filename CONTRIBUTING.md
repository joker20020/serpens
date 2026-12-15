# 贡献指南

[English](CONTRIBUTING.en.md)

欢迎提交问题、修复、功能和文档改进。如果你想用 Serpens 开发自己的应用，可以先按分发版 Quickstart 创建项目。[分发版 Quickstart](docs/quickstart.md)

## 报告问题与提出改进

在 GitHub Issues 中搜索相同问题，有相关讨论时可以补充你的复现结果。提交新问题时，尽量附上以下信息。[提交或查看 Issue](https://github.com/joker20020/serpens/issues)

- Serpens 版本或 Git 提交号、Python 版本和系统版本。Ubuntu 请注明 Wayland 或 X11，桌面问题请注明 Brownfield 或 Isolation。
- 使用的模板、运行命令、最小复现步骤、预期结果和实际结果。
- 相关日志或最小复现项目。分享前移除凭据、令牌和用户数据。

如果改动涉及公开 API、IPC 协议或权限规则，建议先在 Issue 中说明使用场景和兼容性影响。[架构设计](docs/architecture.md) · [IPC 与权限](docs/ipc-security.md)

## 搭建开发环境

将仓库 fork 到自己的 GitHub 账号，克隆后从 `main` 创建工作分支。将示例 URL 中的 `YOUR-USERNAME` 替换为你的 GitHub 用户名。

```bash
git clone https://github.com/YOUR-USERNAME/serpens.git
cd serpens
git switch -c fix/example main
```

安装 Git、uv 和 Python 3.11 或更高版本。运行 npm 测试或修改 Vue、React 模板时，使用与 CI 一致的 Node.js 24 和 npm。Windows 11 x64 使用系统 WebView2 Evergreen Runtime，Serpens 提供 x64 Loader。构建 Windows 安装包时还需要 NSIS。[平台依赖](docs/release.md#构建前准备)

Ubuntu 24.04 x86_64 的原生桌面开发使用系统 Python 3.12 和 GI 绑定。在仓库根目录先完成以下准备。[Ubuntu 桌面验收](docs/release.md#重跑验收)

```bash
sudo apt-get install python3-gi gir1.2-gtk-4.0 gir1.2-webkit-6.0
uv venv --python /usr/bin/python3 --system-site-packages
```

在仓库根目录按锁文件同步开发依赖。

```bash
uv sync --locked
```

## 源码目录

| 路径 | 用途 |
| --- | --- |
| [`src/serpens/`](src/serpens/) | Python 框架、原生窗口宿主、IPC、权限、插件和应用打包 |
| [`src/serpens/scaffold.py`](src/serpens/scaffold.py) 与 [`src/serpens/templates/`](src/serpens/templates/) | 项目生成规则与 Vue、React、纯 HTML 模板 |
| [`packages/api/`](packages/api/) | TypeScript 前端 API、类型声明与测试 |
| [`packages/cli/`](packages/cli/) 与 [`packages/create-serpens/`](packages/create-serpens/) | npm CLI 与项目创建入口 |
| [`plugins/updater/`](plugins/updater/) 与 [`examples/`](examples/) | 独立更新插件与示例应用 |
| [`tests/contracts/`](tests/contracts/) 与 [`tests/e2e/`](tests/e2e/) | 契约测试与原生桌面端到端测试 |

## 验证改动

以下命令均从仓库根目录运行。Python 框架改动运行契约测试，npm CLI 和脚手架改动运行各自的 Node.js 测试。

```bash
uv run --locked python -m pytest tests/contracts
npm ci --prefix packages/api
npm test --prefix packages/api
npm test --prefix packages/cli
npm test --prefix packages/create-serpens
```

- 改动影响 IPC、权限或桌面行为时，在受影响的平台验证 Brownfield 和 Isolation。权限改动同时覆盖允许与拒绝场景。Ubuntu 验收覆盖 Wayland 和 X11。[原生桌面验收命令](docs/release.md#重跑验收)
- 改动涉及 CLI、模板或打包时，用本地 wheel 和 npm tarball 生成一个新项目，按 Quickstart 显式运行 `uv sync`，再验证启动和打包。[本地产物验收](docs/release.md#用本地产物验证安装入口)
- 改动影响用户调用方式或项目配置时，同步更新相关文档和示例。[应用开发](docs/development.md) · [插件开发](docs/plugins.md)
- 发布新版本时，在[中文更新日志](README.md#更新日志)和[英文更新日志](README.en.md#changelog)顶部同步添加版本、发布日期（北京时间）、用户可见的变化和必要的升级步骤。

## 提交 Pull Request

提交前用 `git diff --cached` 检查暂存内容。提交源码、相关测试和文档，把本地发布凭据、虚拟环境及构建产物留在各自的本地目录。

将工作分支推送到自己的 fork，再向 Serpens 的 `main` 发起 Pull Request。说明要解决的问题、关键改动、已运行的测试与平台和 IPC 模式，以及还待验证的场景。有对应 Issue 时，在描述中关联它。
