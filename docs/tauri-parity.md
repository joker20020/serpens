# Serpens 与 Tauri 2 桌面能力对照

最近一次更新为 2026-12-15。基线为 [Tauri 2 文档](https://v2.tauri.org.cn/)、[12 个 JavaScript 模块](https://v2.tauri.app/reference/javascript/api/)、[官方插件和功能目录](https://v2.tauri.app/plugin/)及[项目配置](https://v2.tauri.app/reference/config/)。范围包括 Windows 11、Ubuntu 24.04 的 Wayland 与 X11、macOS。移动端暂缓。

**六个领域均有缺口。** 此表按公开能力核对当前源码，不能据此推断与 Tauri 的包名、调用签名、返回模型或 ABI 兼容。0.3.0 公开包只包含 core、event、path 三个前端子路径。下文的窗口操作、应用信息、托盘自定义菜单项和 macOS 开发宿主属于后续开发版。

[前端接口逐项清单](tauri-api-index.md)基于 `@tauri-apps/api` 2.13.0 的实际声明。313 个名称中，有对应操作的 26 个、受限的 8 个、缺失的 276 个、移动端专用的 3 个。另列出 16 个内置事件。下表同时核对平台宿主、后端、插件及打包能力。

“有”表示该行限定的行为有实现。“部分”表示有具体限制。“缺”表示没有框架级接口。“待验”表示存在实现，尚需原生验证。可安装第三方 Python 库不计入覆盖。macOS 处于实验阶段，不能沿用 Linux 的测试结论。

“计划阶段”列链接到[桌面能力补齐计划](desktop-parity-plan.md)。阶段号表示计划归属，支持状态仍以各平台实测为准。

## 验收依据

阶段 11 的 [Windows 安装联测](notifications.md)单独记录两种模式的通知中心和全局快捷键实测结果。

以下记录对应[代码版本 a6072b2](https://github.com/joker20020/serpens/tree/a6072b2)。

- Windows 11 x64 的 WebView2 原生回归共通过 26 项 Brownfield、30 项 Isolation。托盘回归使用模拟通知图标和系统消息，调用真实 WebView2。仍需人工检查资源管理器实际图标、键盘、鼠标与多显示器位置。
- Ubuntu 24.04 在 [Wayland 和 X11](https://github.com/joker20020/serpens/actions/runs/49316101329) 上分别覆盖两种模式的原生和已安装程序。[分发测试](https://github.com/joker20020/serpens/actions/runs/49316101403)另覆盖 pip 与 npm 创建的应用。
- macOS 26 的[开发宿主回归](https://github.com/joker20020/serpens/actions/runs/49316101439)通过 4 个用例。Brownfield 和 Isolation 均验证命令往返、越权拒绝、无边框启动、原生菜单恢复及独立托盘窗口。测试用 AppKit 触发菜单项和状态栏按钮，检查菜单窗口收起、恢复和主窗口会话保持。其他系统版本、完整桌面回归和打包仍未验收。

## 1. 窗口与 WebView

对照 [window](https://v2.tauri.app/reference/javascript/api/namespacewindow/)、[webview](https://v2.tauri.app/reference/javascript/api/namespacewebview/)、[webviewWindow](https://v2.tauri.app/reference/javascript/api/namespacewebviewwindow/) 和 [dpi](https://v2.tauri.app/reference/javascript/api/namespacedpi/)。实现见 [Windows](../src/serpens/host/windows.py)、[GTK](../src/serpens/host/linux.py)、[AppKit](../src/serpens/host/macos.py) 和 [窗口权限测试](../tests/e2e/test_window_api.py)。

| 操作 | Windows | Ubuntu | macOS | 边界 | 计划阶段 |
| --- | --- | --- | --- | --- | --- |
| 清单声明多个窗口、每窗独立会话 | 有 | 有 | 有 | 一窗一个系统 WebView | — |
| 获取当前窗口、标签和标题、修改标题 | 有 | 有 | 待验 | 只操作发起请求的文档 | [12](desktop-parity-plan.md#p12) |
| 初始尺寸、隐藏标题栏、运行中切换装饰 | 有 | 有 | 部分 | macOS 已验证无边框启动，动态切换待验。关闭装饰需自备窗口按钮 | [12](desktop-parity-plan.md#p12) |
| 显示、隐藏、请求焦点、关闭 | 有 | 有 | 待验 | 需逐项授权 | [12](desktop-parity-plan.md#p12) |
| 最小化、恢复、最大化、还原、切换最大化 | 有 | 有 | 部分 | 受窗口管理器及原生样式限制 | [12](desktop-parity-plan.md#p12) |
| 查询可见性、最大化状态、系统装饰 | 有 | 有 | 待验 | 读取宿主实际状态 | [12](desktop-parity-plan.md#p12) |
| 自定义拖动 | 部分 | 部分 | 待验 | 需真实按下鼠标，合成事件不能证明原生拖动 | [12](desktop-parity-plan.md#p12)、[14](desktop-parity-plan.md#p14) |
| DPI 与缩放 | 部分 | 部分 | 部分 | 有宿主缩放处理，缺前端逻辑/物理坐标、显示器枚举及切屏事件 | [14](desktop-parity-plan.md#p14) |
| 窗口图标 | 有 | 部分 | 缺 | Wayland 依赖桌面文件和应用 ID | [12](desktop-parity-plan.md#p12)、[15](desktop-parity-plan.md#p15) |
| 导航限制、文档重载及会话撤销 | 有 | 有 | 待验 | 加载本地静态资源 | [12](desktop-parity-plan.md#p12) |
| 运行时创建、枚举、按标签取任意窗口、父子窗口 | 缺 | 缺 | 缺 | 不能从网页指定任意窗口句柄 | [14](desktop-parity-plan.md#p14) |
| 任意位置与尺寸读写、居中、大小约束、边缘拖拽缩放 | 缺 | 缺 | 缺 | 预设尺寸与托盘定位不等于通用几何 API | [14](desktop-parity-plan.md#p14) |
| 通用置顶置底、跳过任务栏、所有工作区、置焦许可 | 缺 | 缺 | 缺 | 系统托盘专用行为单列 | [14](desktop-parity-plan.md#p14) |
| 关闭前拦截与阻止、强制销毁、禁用窗口或系统按钮 | 缺 | 缺 | 缺 | 关闭回调尚无阻止协议 | [14](desktop-parity-plan.md#p14) |
| 全屏、指定显示器全屏、macOS 简单全屏与标题栏风格 | 缺 | 缺 | 缺 | 隐藏装饰与全屏是不同操作 | [14](desktop-parity-plan.md#p14) |
| 主题、背景、阴影、透明与平台特效 | 缺 | 缺 | 缺 | CSS 只影响网页 | [14](desktop-parity-plan.md#p14) |
| 进度条、角标、叠加图标、请求注意、内容保护 | 缺 | 缺 | 缺 | 需要独立系统适配 | [14](desktop-parity-plan.md#p14) |
| 光标捕获、形状、位置、隐藏、鼠标穿透 | 缺 | 缺 | 缺 | 缺原生接口 | [14](desktop-parity-plan.md#p14) |
| 子 WebView 创建、重挂、独立定位、缩放、清浏览数据 | 缺 | 缺 | 缺 | 每窗目前绑定一个视图 | [14](desktop-parity-plan.md#p14) |

## 2. 菜单与托盘

对照 [menu](https://v2.tauri.app/reference/javascript/api/namespacemenu/)、[tray](https://v2.tauri.app/reference/javascript/api/namespacetray/) 和 [系统托盘指南](https://v2.tauri.app/learn/system-tray/)。证据见 [Windows 托盘测试](../tests/e2e/test_windows_tray.py) 和 [Ubuntu D-Bus 测试](../tests/e2e/test_linux_tray.py)。

| 功能 | Windows | Ubuntu | macOS | 说明 | 计划阶段 |
| --- | --- | --- | --- | --- | --- |
| 最小化后驻留、恢复原文档、退出 | 有 | 部分 | 部分 | macOS 已验证隐藏与恢复。Ubuntu 需桌面提供 StatusNotifierWatcher，失败回退为普通最小化 | [12](desktop-parity-plan.md#p12) |
| [独立托盘窗口](windows-and-tray.md)、主窗口恢复、失焦收起 | 有 | 部分 | 部分 | macOS 已验证主动收起和恢复，失焦待人工验证。[回归](../tests/e2e/test_tray_popup.py)覆盖隐藏启动、动作权限和窗口复用。Linux 面板决定右键行为和窗口位置 | [12](desktop-parity-plan.md#p12)、[15](desktop-parity-plan.md#p15) |
| 原生右键菜单 | 有 | 部分 | 部分 | macOS 已验证原生菜单项动作，物理右键待验。Windows 收到 WM_CONTEXTMENU，Linux 发布 DBusMenu，面板决定手势 | [12](desktop-parity-plan.md#p12)、[15](desktop-parity-plan.md#p15) |
| 翻译打开及退出、增加 Python 回调 | 有 | 有 | 待验 | 启动时注册扁平菜单 | [12](desktop-parity-plan.md#p12) |
| 托盘图标常驻、多个托盘、按 ID 获取或移除 | 缺 | 缺 | 缺 | 当前绑定首个窗口的最小化生命周期 | [15](desktop-parity-plan.md#p15) |
| 动态图标、模板图标、提示、左/右键弹出策略 | 缺 | 缺 | 缺 | 当前使用应用图标和标题 | [15](desktop-parity-plan.md#p15) |
| 悬停、移入移出、双击、鼠标按钮和坐标事件 | 缺 | 缺 | 缺 | 内部原生回调未完整开放 | [15](desktop-parity-plan.md#p15) |
| 应用菜单栏、每窗菜单、通用上下文菜单 | 缺 | 缺 | 缺 | 托盘菜单不能替代菜单栏 | [15](desktop-parity-plan.md#p15) |
| 子菜单、分隔符、预定义、勾选、图标、快捷键、禁用 | 缺 | 缺 | 缺 | 缺统一菜单模型 | [15](desktop-parity-plan.md#p15) |
| 运行时增删、排序、查询、更新菜单项 | 缺 | 缺 | 缺 | 缺可释放的菜单对象 | [15](desktop-parity-plan.md#p15) |

## 3. 事件、IPC 与生命周期

参考 [core](https://v2.tauri.app/reference/javascript/api/namespacecore/)、[event](https://v2.tauri.app/reference/javascript/api/namespaceevent/) 和 [mocks](https://v2.tauri.app/reference/javascript/api/namespacemocks/)。证据见 [会话](../src/serpens/ipc/protocol.py)、[事件与会话回归](../tests/e2e/test_bridge.py)、[调度与资源回归](../tests/e2e/test_runtime.py)。

| 能力 | Windows / Ubuntu | macOS | 说明 | 计划阶段 |
| --- | --- | --- | --- | --- |
| invoke、桥探测、异步、乱序返回、超时和取消 | 有 | 部分 | macOS 已验证命令往返。自有 JSON 协议及类型声明 | [12](desktop-parity-plan.md#p12)、[13](desktop-parity-plan.md#p13) |
| Brownfield、Isolation、按窗口和作用域授权 | 有 | 有 | macOS 已验证主窗口和菜单窗口分别授权及作用域拒绝。权限校验在 Python，见 [IPC 约束](ipc-security.md) | — |
| Python 广播、前端 listen 和取消订阅 | 有 | 待验 | 逐会话匹配 topic 与 filter | [12](desktop-parity-plan.md#p12) |
| 事件确认与背压 | 有 | 待验 | 受未确认事件数量限制 | [12](desktop-parity-plan.md#p12) |
| 前端 once 一次性订阅 | 有 | 待验 | 0.4.0 的 [TypeScript 接口](../packages/api/src/event.ts)复用原有授权。覆盖提前取消、连续到达和异常清理 | [12](desktop-parity-plan.md#p12) |
| 前端 emit、emitTo、按窗口及 WebView 定向 | 缺 | 缺 | 需要独立发送与接收权限 | [13](desktop-parity-plan.md#p13) |
| 生命周期 | 部分 | 待验 | Python 插件可收到创建、导航、就绪、关闭等通知 | [13](desktop-parity-plan.md#p13) |
| 前端焦点、移动、尺寸、主题、缩放、关闭请求、拖放、挂起及恢复 | 缺 | 缺 | 内部状态尚无完整公共事件流 | [13](desktop-parity-plan.md#p13)、[14](desktop-parity-plan.md#p14) |
| 资源、二进制和流式 Channel | 部分 | 待验 | 有文档级分页句柄，缺通用流式通道与前端资源类 | [13](desktop-parity-plan.md#p13) |
| 动态权限查询/请求、文件 URL 转换、回调转换 | 缺 | 缺 | 只有静态授权与限定来源的资源映射 | [13](desktop-parity-plan.md#p13) |
| 前端 mockIPC、mockWindows、清理与资源 URL 模拟 | 缺 | 缺 | 仓库内可注入测试桥，未提供公开模拟工具 | [13](desktop-parity-plan.md#p13) |

## 4. 应用与系统集成

参考 [app](https://v2.tauri.app/reference/javascript/api/namespaceapp/)、[image](https://v2.tauri.app/reference/javascript/api/namespaceimage/) 和 [path](https://v2.tauri.app/reference/javascript/api/namespacepath/)。参见 [Python 目录实现](../src/serpens/paths.py)、[能力表](../src/serpens/ipc/authority.py) 和 [系统目录测试](../tests/e2e/test_path_bridge.py)。

| 能力 | Windows / Ubuntu | macOS | 说明 | 计划阶段 |
| --- | --- | --- | --- | --- |
| 应用名、标识符、版本 | 有 | 待验 | 按字段授权 | [12](desktop-parity-plan.md#p12) |
| 应用退出 | 部分 | 待验 | Python AppHandle 可请求正常退出 | [15](desktop-parity-plan.md#p15) |
| 框架版本、包类型、主题、Dock、应用级显示隐藏、浏览器配置清理 | 缺 | 缺 | 暂无对应公开 API | [15](desktop-parity-plan.md#p15) |
| 应用数据、配置、缓存、桌面、文档、下载、音乐、视频 | 有 | 部分 | macOS 已验证应用数据目录。目录授权不包含文件读写 | [12](desktop-parity-plan.md#p12) |
| 应用本地数据、日志、资源、运行时、字体、模板、公共、图片和其他基础目录 | 缺 | 缺 | 暂无完整 BaseDirectory 映射 | [15](desktop-parity-plan.md#p15) |
| basename、dirname、join、normalize、resolve、扩展名和路径分隔符等前端工具 | 缺 | 缺 | Python 可用 pathlib，未提供平台一致的前端接口 | [15](desktop-parity-plan.md#p15) |
| 应用图标文件与启动图 | 有 | 部分 | macOS 暂无应用包图标 | [12](desktop-parity-plan.md#p12)、[15](desktop-parity-plan.md#p15) |
| 通用 Image、RGBA、从字节及文件创建、转换与释放 | 缺 | 缺 | 只处理部分宿主图标格式 | [15](desktop-parity-plan.md#p15) |

## 5. 插件与官方扩展

按 [Tauri 官方插件目录](https://v2.tauri.app/plugin/) 核对 30 项。26 个桌面条目中，8 项有部分对应能力，18 项缺少相应插件，另有 4 个移动端条目暂缓。Serpens 有 [插件发现、依赖排序、权限、命令、事件和生命周期](plugins.md)，可用 CLI 安装本地 wheel 或发行包。[插件回归](../tests/e2e/test_extensions.py) 覆盖可选 Python 工作进程和退出清理。macOS 插件平台声明已接入，现有插件仍须独立声明 macOS 支持。

| 官方插件 | 桌面覆盖 | 对应实现或缺口 | 计划阶段 |
| --- | --- | --- | --- |
| Autostart | 缺 | 开机自启、查询和取消 | [16](desktop-parity-plan.md#p16) |
| CLI | 缺 | 打包后应用的参数定义与解析，开发工具 CLI 单列 | [16](desktop-parity-plan.md#p16) |
| Clipboard | 缺 | 文本、图片剪贴板 | [16](desktop-parity-plan.md#p16) |
| Deep Linking | 部分 | [Windows 自定义协议注册与按路由授权的启动事件](activation.md)，缺其他桌面平台与独立插件 | [10](desktop-parity-plan.md#p10)、[16](desktop-parity-plan.md#p16) |
| Dialog | 缺 | 文件、文件夹和消息框 | [16](desktop-parity-plan.md#p16) |
| File System | 缺 | 目录授权之外的文件操作及监听 | [16](desktop-parity-plan.md#p16) |
| Geolocation | 缺 | 定位与系统授权 | [16](desktop-parity-plan.md#p16) |
| Global Shortcut | 部分 | [Windows 开发版](global-shortcut.md)支持按动作批量注册、查询、注销和按下事件。已用 Windows 合成按键验证失焦触发，缺释放事件及 Ubuntu、macOS 后端 | [8](desktop-parity-plan.md#p8)、[12](desktop-parity-plan.md#p12) |
| HTTP Client | 缺 | 通用带作用域的网络客户端 | [16](desktop-parity-plan.md#p16) |
| Localhost | 缺 | 本地 HTTP 静态资源服务器 | [16](desktop-parity-plan.md#p16) |
| Logging | 缺 | 持久化、轮转和前端日志；诊断跟踪只覆盖 IPC | [16](desktop-parity-plan.md#p16) |
| Notifications | 部分 | [Windows 安装版](notifications.md)支持权限查询、按类别投递、替换、撤回、关闭和点击激活。缺 Ubuntu、macOS、定时通知和多按钮动作 | [11](desktop-parity-plan.md#p11)、[12](desktop-parity-plan.md#p12) |
| Opener | 部分 | Linux 可转交用户点击的外链，缺统一打开文件及定位目录接口 | [16](desktop-parity-plan.md#p16) |
| OS Information | 缺 | doctor 只用于本地诊断 | [16](desktop-parity-plan.md#p16) |
| Persisted Scope | 缺 | 运行时授权持久化 | [16](desktop-parity-plan.md#p16) |
| Positioner | 部分 | Windows 与 macOS 托盘专用工作区定位。缺通用屏幕边缘、角落、显示器与窗口相对定位插件 | [16](desktop-parity-plan.md#p16) |
| Process | 部分 | 可退出，缺应用重启和前端进程 API | [16](desktop-parity-plan.md#p16) |
| Shell | 缺 | 可选 Python worker 不提供任意外部命令或 sidecar | [16](desktop-parity-plan.md#p16) |
| Single Instance | 部分 | [Windows 安装版](activation.md)按用户和会话转发文件与 URL 并恢复目标窗口，缺其他桌面平台与独立插件 | [10](desktop-parity-plan.md#p10)、[16](desktop-parity-plan.md#p16) |
| SQL | 缺 | 数据库连接、迁移与查询插件 | [16](desktop-parity-plan.md#p16) |
| Store | 缺 | 持久化键值、变更通知 | [16](desktop-parity-plan.md#p16) |
| Stronghold | 缺 | 加密保管库接口 | [16](desktop-parity-plan.md#p16) |
| Updater | 部分 | [签名清单及安装](updater.md) 适用 Windows、Ubuntu，缺 macOS 支持 | [9](desktop-parity-plan.md#p9)、[16](desktop-parity-plan.md#p16)、[18](desktop-parity-plan.md#p18) |
| Upload | 缺 | 通用上传下载与进度事件 | [16](desktop-parity-plan.md#p16) |
| Websocket | 缺 | 连接、订阅及断开 | [16](desktop-parity-plan.md#p16) |
| Window State | 缺 | 窗口尺寸、位置及最大化状态恢复 | [16](desktop-parity-plan.md#p16) |
| Barcode Scanner、Biometric、Haptics、NFC | 暂缓 | 移动端专项，本轮不承诺 | — |

## 6. 工具链、打包与发行

对照 [Tauri 分发指南](https://v2.tauri.app/distribute/) 与 [配置参考](https://v2.tauri.app/reference/config/)。证据见 [构建与安装验收](release.md)、[运行环境收集](../src/serpens/bundle.py)、[Windows 安装器](../src/serpens/build_windows.py) 和 [Debian 构建器](../src/serpens/build_deb.py)。

| 能力 | Windows | Ubuntu | macOS | 计划阶段 |
| --- | --- | --- | --- | --- |
| npm 及 Python 脚手架、uv、Vue、React、纯 HTML | 有 | 有 | 部分 | [12](desktop-parity-plan.md#p12) |
| 系统 WebView、静态资源、doctor 与 dev | 有 | 有 | 部分 | [12](desktop-parity-plan.md#p12) |
| 开发服务器 HMR、统一调试工具和前端开发代理 | 缺 | 缺 | 缺 | [17](desktop-parity-plan.md#p17) |
| 图标生成、多分辨率转换、构建钩子、外部二进制收集 | 缺 | 缺 | 缺 | [17](desktop-parity-plan.md#p17) |
| 携带 Python 环境并验证已安装应用 | 有 | 有 | 缺 | [12](desktop-parity-plan.md#p12)、[18](desktop-parity-plan.md#p18) |
| NSIS 安装、快捷方式、卸载、升级、WebView2 引导 | 有 | 不适用 | 不适用 | — |
| MSI、商店分发、安装包签名 | 缺 | 不适用 | 不适用 | [18](desktop-parity-plan.md#p18) |
| deb、桌面入口和升级 | 不适用 | 有 | 不适用 | — |
| AppImage、RPM、Flatpak、Snap、AUR 等分发 | 不适用 | 缺 | 不适用 | [18](desktop-parity-plan.md#p18) |
| .app、DMG、签名、公证和 App Store | 不适用 | 不适用 | 缺 | [12](desktop-parity-plan.md#p12)、[18](desktop-parity-plan.md#p18) |
| [安装器多语言与许可](windows-installer.md) | 部分，简体中文和英文、本地化许可、静默摘要确认 | 缺 | 缺 | [9](desktop-parity-plan.md#p9)、[12](desktop-parity-plan.md#p12) |
| 安装范围选择 | 部分，支持安装时选择，[两种范围的流水线](https://github.com/joker20020/serpens/actions/runs/49332809358)已通过，UAC 与第二账户待验 | 缺 | 缺 | [9](desktop-parity-plan.md#p9)、[12](desktop-parity-plan.md#p12) |
| [文件关联与自定义协议](activation.md) | 有，NSIS 安装版 | 缺 | 缺 | [10](desktop-parity-plan.md#p10)、[12](desktop-parity-plan.md#p12)、[18](desktop-parity-plan.md#p18) |
| 更新清单签名与验证 | 有 | 有 | 缺 | [16](desktop-parity-plan.md#p16)、[18](desktop-parity-plan.md#p18) |
| 原生宿主自动测试 | 有 | 有 | 部分 | [12](desktop-parity-plan.md#p12) |
| 通用 WebDriver、面向应用作者的测试 SDK | 缺 | 缺 | 缺 | [17](desktop-parity-plan.md#p17) |

## 验收顺序

按[桌面能力补齐计划](desktop-parity-plan.md)推进。阶段 7–12 优先完成 Global Shortcut、Notifications 及五项安装器能力，阶段 13–18 处理其余桌面缺口。每行末尾的数字链接到具体任务。已有能力继续回归，移动端暂缓。

每次扩展同步修改此表、相应 API 文档与验收用例。尚未通过的平台保持待验或部分支持。
