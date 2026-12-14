# 阶段 12–18 验收记录

2026-12-15，0.4.0 开发版。对照[实施计划](desktop-parity-plan.md)与[功能表](tauri-parity.md)。Windows 本地测试环境为 Windows 11 x64、Python 3.11.3、uv 0.10.2、Node 24.13.1、WebView2 和 EdgeDriver 158.0.4370.61。提交对应的运行记录以 [Actions](https://github.com/joker20020/serpens/actions) 中的提交号为准。

## 源码位置

| 目录 | 责任 |
| --- | --- |
| [host](../src/serpens/host/) | Win32、GTK、AppKit 和 WebView 事件循环、菜单与原生控件 |
| [ipc](../src/serpens/ipc/) 与 [desktop.py](../src/serpens/desktop.py) | 消息、授权、文档级资源和 UI 线程调度 |
| [extensions](../src/serpens/extensions/) 与 [plugins](../plugins/) | 插件行为、独立 wheel 描述、快捷键、通知与更新 |
| [tooling](../src/serpens/tooling/) 与 [distribution](../src/serpens/distribution/) | 图标、构建钩子、分发格式、激活和卸载清理。原 NSIS、deb 构建入口保持兼容 |
| [packages](../packages/) | API、CLI、脚手架与插件 TypeScript 包 |
| [contracts](../tests/contracts/)、[e2e](../tests/e2e/)、[platforms](../tests/platforms/) | 契约、双模式真实 WebView 与目标系统服务测试 |

## CI 复验

首批 [macOS 26 运行器](https://github.com/joker20020/serpens/actions/runs/49355162196)通过两种模式的 WKWebView、菜单、托盘、插件和迁移后应用包测试。该记录不覆盖后加的嵌入视图、拖放或其他 CPU 架构。首批 Linux 结果暴露 Wayland 窗口初始化问题。修正 GDK 类型加载时序后，[Ubuntu 24.04](https://github.com/joker20020/serpens/actions/runs/49355871815)两种模式的 Wayland 原生测试和四组 deb 安装、离线启动、升级和卸载测试通过。另见 [Windows 安装器](https://github.com/joker20020/serpens/actions/runs/49355871636)与 [npm、pip 分发验收](https://github.com/joker20020/serpens/actions/runs/49355871665)。

后续 [010b8c1 的 Ubuntu 验收](https://github.com/joker20020/serpens/actions/runs/49356983295)新增 GTK 子视图和拖放，Wayland 两种模式均通过。对应 [macOS 任务](https://github.com/joker20020/serpens/actions/runs/49356983349)因托管运行器容量不足未能启动。后续工作流按 [GitHub 运行器标签](https://docs.github.com/en/actions/how-tos/write-workflows/choose-where-workflows-run/choose-the-runner-for-a-job)将 macOS 26 Intel 和 arm64 拆开验证。每次提交以该次作业状态为准。

## 本地结果

| 阶段 | 测试结果 | 仍需原生验证的范围 |
| --- | --- | --- |
| 12 | Linux、macOS 的插件、配置与构建器有契约测试及独立工作流 | 两种 Linux 显示后端和 macOS 原生服务，尤其是 Wayland 快捷键门户、系统同意或拒绝、通知冷启动 |
| 13 | 两种模式真实跨文档定向收发、拒绝、背压、重载失效、Channel 与缓冲区通过。16 个事件分别测试订阅、投递和撤权 | 系统休眠、恢复和全部原生硬件事件 |
| 14–15 | Win32 父子窗口重挂、嵌入视图、菜单、双托盘、任务栏进度、叠加图标和浏览数据清理。使用合成文件数据通过原生拖放回调到达网页 | 手动鼠标拖放、多屏热插拔、视觉效果及桌面面板重启。WebKit 新增[嵌入子视图](../tests/platforms/test_unix_children.py)和[文件拖放](../tests/platforms/test_unix_drop.py)专项，需以新增工作流结果为准 |
| 16 | 两种模式加载全部 23 个插件，检查未授权调用，实际调用 CLI、OS、Store、单实例。独立更新器、传输和权限有契约测试 | 系统选择器、定位授权、开机登录、全机更新及签名回滚等实际交互 |
| 17 | 本地 wheel 与 npm 包创建 HTML、Vue、React。Vite 双模式渲染、调用和拒绝通过。React Isolation 与 Vue Brownfield 组件热更新保留原文档，关闭 Vite 后目录包可独立启动。测试 SDK 和 Selenium 各自跑通两模式 | GTK 与 WKWebView 使用原生测试 SDK，未提供等同 Windows 的 Selenium 接入 |
| 18 | HTML 模板 Brownfield 和 Isolation 在当前用户 NSIS 和 WiX 5 MSI 下完成安装、启动、拒绝越权和卸载。核对活动注册项、安装目录、快捷方式和探针缓存。Isolation 还核对自建设置文件保留。Windows SDK 构建并检查两种模式的未签名 MSIX | 受信签名、MSIX 安装、干净机器、交互 UAC、第二账户、各目标发行版、Apple 签名公证与商店审核 |

增加 WebKit 子视图与拖放后，Windows 本地 Python 契约和平台测试 341 项通过，16 项依赖 POSIX 或 Unix 原生环境而跳过。Windows 端到端 Brownfield 34 项通过，11 项跳过（含 4 项 Isolation 专属）。Isolation 38 项通过，7 项跳过。两组均跳过 GTK 专属项目。另行开启的 Windows 三格式专项 3 项通过。四个 TS 包共 18 项通过。运行[声明核对](tauri-api-index.md#复核方式)可检查 310 个桌面名称的入口映射，不能替代行为测试。

## 复现

使用已同步的仓库环境，安装可选传输测试依赖、Windows 插件依赖和 NSIS。真实安装测试会在当前账户创建并卸载临时测试应用。建议在有图形会话的测试机执行。EdgeDriver 选项见[测试 SDK](testing-sdk.md)。

```powershell
$env:SERPENS_TEST_INSTALL = "1"
$env:SERPENS_MAKENSIS = "${env:ProgramFiles(x86)}\NSIS\makensis.exe"
uv run --no-sync pytest tests/contracts tests/platforms -q -rs
$env:SERPENS_TEST_NOTIFY_ICON = "1"
$env:SERPENS_TEST_ALL_DESKTOP_PLUGINS = "1"
foreach ($mode in "brownfield", "isolation") {
    uv run --no-sync pytest tests/e2e --desktop windows --ipc-mode $mode -q -rs
}
foreach ($package in "api", "plugin-desktop", "plugin-global-shortcut", "plugin-notifications") {
    npm.cmd ci --prefix "packages/$package"
    npm.cmd test --prefix "packages/$package"
}
```

[Windows 三格式专项](../tests/platforms/test_windows_formats.py)需要在 PATH 提供 WiX v5 和 Windows SDK 的 MakeAppx，或按[构建工具](developer-tools.md)设置工具路径。保留前文的 NSIS 环境变量。在真实安装中，测试会插入模拟缓存与设置文件，分别检查删除及保留行为。测试使用独立的随机应用 ID，不签名、不发布。

```powershell
$env:SERPENS_TEST_WINDOWS_FORMATS = "1"
uv run --no-sync pytest tests/platforms/test_windows_formats.py -v
```

各后端单独验收，参阅 [Ubuntu 工作流](../.github/workflows/ubuntu-acceptance.yml)、[macOS 工作流](../.github/workflows/macos-acceptance.yml)和[分发工作流](../.github/workflows/distribution-acceptance.yml)。CI 中合成的系统消息和虚拟显示环境不能替代人工交互。
