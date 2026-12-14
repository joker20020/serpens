# Serpens 与 Tauri 2 桌面能力对照

最近一次更新为 2026-12-15。基线为 [Tauri 2 文档](https://v2.tauri.org.cn/)、[12 个 JavaScript 模块](https://v2.tauri.app/reference/javascript/api/)、[官方插件和功能目录](https://v2.tauri.app/plugin/)及[项目配置](https://v2.tauri.app/reference/config/)。范围包括 Windows 11、Ubuntu 24.04 的 Wayland 与 X11、macOS。移动端暂缓。

**六个领域均有缺口。** 此表按公开能力核对当前源码，不能据此推断与 Tauri 的包名、调用签名、返回模型或 ABI 兼容。0.3.0 公开包只包含 core、event、path 三个前端子路径。下文的窗口操作、应用信息、托盘自定义菜单项和 macOS 开发宿主属于后续开发版。

[前端接口逐项清单](tauri-api-index.md)按官方 2.13.0 声明跟踪 313 个名称和 16 个内置事件。[阶段 12–18 验收记录](desktop-acceptance.md)区分实测、契约测试和仍需原生验证的操作。

“有”表示该行限定的行为有实现。“部分”表示有具体限制。“缺”表示没有框架级接口。“待验”表示存在实现，尚需原生验证。可安装第三方 Python 库不计入覆盖。macOS 处于实验阶段，不能沿用 Linux 的测试结论。

“计划阶段”列链接到[桌面能力补齐计划](desktop-parity-plan.md)。阶段号表示计划归属，支持状态仍以各平台实测为准。

## 验收依据

参阅阶段 11 的 [Windows 安装联测](notifications.md)、开发版的[窗口与菜单](desktop-api.md)、[消息与资源](ipc-resources.md)、[测试 SDK](testing-sdk.md)和[构建工具](developer-tools.md)。

以下记录对应[代码版本 a6072b2](https://github.com/joker20020/serpens/tree/a6072b2)。

- Windows 11 x64 的 WebView2 原生回归共通过 26 项 Brownfield、30 项 Isolation。托盘回归使用模拟通知图标和系统消息，调用真实 WebView2。仍需人工检查资源管理器实际图标、键盘、鼠标与多显示器位置。
- Ubuntu 24.04 在 [Wayland 和 X11](https://github.com/joker20020/serpens/actions/runs/49316101329) 上分别覆盖两种模式的原生和已安装程序。[分发测试](https://github.com/joker20020/serpens/actions/runs/49316101403)另覆盖 pip 与 npm 创建的应用。
- macOS 26 的[开发宿主回归](https://github.com/joker20020/serpens/actions/runs/49316101439)通过 4 个用例。Brownfield 和 Isolation 均验证命令往返、越权拒绝、无边框启动、原生菜单恢复及独立托盘窗口。测试用 AppKit 触发菜单项和状态栏按钮，检查菜单窗口收起、恢复和主窗口会话保持。其他系统版本、完整桌面回归和打包仍未验收。

## 1. 窗口与 WebView

对照 [window](https://v2.tauri.app/reference/javascript/api/namespacewindow/)、[webview](https://v2.tauri.app/reference/javascript/api/namespacewebview/)、[webviewWindow](https://v2.tauri.app/reference/javascript/api/namespacewebviewwindow/) 和 [dpi](https://v2.tauri.app/reference/javascript/api/namespacedpi/)。实现见 [Windows](../src/serpens/host/windows.py)、[GTK](../src/serpens/host/linux.py)、[AppKit](../src/serpens/host/macos.py) 和 [窗口权限测试](../tests/e2e/test_window_api.py)。

| 操作 | Windows | Ubuntu | macOS | 边界 | 计划阶段 |
| --- | --- | --- | --- | --- | --- |
| 清单声明多个窗口、每窗独立会话 | 有 | 有 | 有 | 每个顶层窗口有自己的主视图，嵌入子视图也有独立会话 | — |
| 获取当前窗口、标签和标题、修改标题 | 有 | 有 | 待验 | 跨窗口操作需要授权目标和实例 | [12](desktop-parity-plan.md#p12) |
| 初始尺寸、隐藏标题栏、运行中切换装饰 | 有 | 有 | 部分 | macOS 已验证无边框启动，动态切换待验。关闭装饰需自备窗口按钮 | [12](desktop-parity-plan.md#p12) |
| 显示、隐藏、请求焦点、关闭 | 有 | 有 | 待验 | 需逐项授权 | [12](desktop-parity-plan.md#p12) |
| 最小化、恢复、最大化、还原、切换最大化 | 有 | 有 | 部分 | 受窗口管理器及原生样式限制 | [12](desktop-parity-plan.md#p12) |
| 查询可见性、最大化状态、系统装饰 | 有 | 有 | 待验 | 读取宿主实际状态 | [12](desktop-parity-plan.md#p12) |
| 自定义拖动 | 部分 | 部分 | 待验 | 需真实按下鼠标，合成事件不能证明原生拖动 | [12](desktop-parity-plan.md#p12)、[14](desktop-parity-plan.md#p14) |
| DPI 与缩放 | 部分 | 待验 | 待验 | 逻辑与物理坐标、显示器枚举、宿主缩放，跨屏切换待硬件验证 | [14](desktop-parity-plan.md#p14) |
| 窗口图标 | 有 | 部分 | 待验 | Wayland 依赖桌面元数据，macOS 支持包图标 | [12](desktop-parity-plan.md#p12)、[15](desktop-parity-plan.md#p15) |
| 导航限制、文档重载及会话撤销 | 有 | 有 | 待验 | 静态入口，开发模式可显式启用本地 Vite | [12](desktop-parity-plan.md#p12) |
| 运行时创建、枚举、按标签取任意窗口、父子窗口 | 有 | 待验 | 待验 | 仅限预声明标签，按实例校验，父子绑定和退出见专项验收 | [14](desktop-parity-plan.md#p14) |
| 任意位置与尺寸读写、居中、大小约束、边缘拖拽缩放 | 部分 | 部分 | 待验 | Wayland 的绝对位置由合成器决定。边缘拖动需实际指针 | [14](desktop-parity-plan.md#p14) |
| 通用置顶置底、跳过任务栏、所有工作区、置焦许可 | 部分 | 部分 | 部分 | 工作区、任务栏与置焦按后端限制 | [14](desktop-parity-plan.md#p14) |
| 关闭前拦截与阻止、强制销毁、禁用窗口或系统按钮 | 部分 | 待验 | 待验 | 可拒绝关闭，带超时。按钮及强制销毁依赖宿主 | [14](desktop-parity-plan.md#p14) |
| 全屏、指定显示器全屏、macOS 简单全屏与标题栏风格 | 部分 | 部分 | 待验 | 指定显示器全屏和标题栏风格分别受平台限制 | [14](desktop-parity-plan.md#p14) |
| 主题、背景、阴影、透明与平台特效 | 部分 | 部分 | 部分 | 主题、背景及 Windows 外观操作。未承诺全透明 | [14](desktop-parity-plan.md#p14) |
| 进度条、角标、叠加图标、请求注意、内容保护 | 部分 | 部分 | 部分 | Windows 任务栏进度、叠加图标和内容保护。Ubuntu 启动栏进度、数字角标和 X11 紧急提示取决于桌面环境。Mac 应用角标待验 | [14](desktop-parity-plan.md#p14) |
| 光标捕获、形状、位置、隐藏、鼠标穿透 | 部分 | 部分 | 部分 | Windows 支持原生抓取、定位和穿透，GTK 支持光标形状和隐藏，AppKit 支持鼠标穿透 | [14](desktop-parity-plan.md#p14) |
| 子 WebView 创建、重挂、独立定位、缩放、清浏览数据 | 部分 | 部分 | 部分 | WebKit 在顶层窗口嵌入一层，重挂需授权，清理仅限当前存储 | [14](desktop-parity-plan.md#p14) |

## 2. 菜单与托盘

对照 [menu](https://v2.tauri.app/reference/javascript/api/namespacemenu/)、[tray](https://v2.tauri.app/reference/javascript/api/namespacetray/) 和 [系统托盘指南](https://v2.tauri.app/learn/system-tray/)。证据见 [Windows 托盘测试](../tests/e2e/test_windows_tray.py) 和 [Ubuntu D-Bus 测试](../tests/e2e/test_linux_tray.py)。

| 功能 | Windows | Ubuntu | macOS | 说明 | 计划阶段 |
| --- | --- | --- | --- | --- | --- |
| 最小化后驻留、恢复原文档、退出 | 有 | 部分 | 部分 | macOS 已验证隐藏与恢复。Ubuntu 需桌面提供 StatusNotifierWatcher，失败回退为普通最小化 | [12](desktop-parity-plan.md#p12) |
| [独立托盘窗口](windows-and-tray.md)、主窗口恢复、失焦收起 | 有 | 部分 | 部分 | macOS 已验证主动收起和恢复，失焦待人工验证。[回归](../tests/e2e/test_tray_popup.py)覆盖隐藏启动、动作权限和窗口复用。Linux 面板决定右键行为和窗口位置 | [12](desktop-parity-plan.md#p12)、[15](desktop-parity-plan.md#p15) |
| 原生右键菜单 | 有 | 部分 | 部分 | macOS 已验证原生菜单项动作，物理右键待验。Windows 收到 WM_CONTEXTMENU，Linux 发布 DBusMenu，面板决定手势 | [12](desktop-parity-plan.md#p12)、[15](desktop-parity-plan.md#p15) |
| 翻译打开及退出、增加 Python 回调 | 有 | 有 | 待验 | 启动时注册扁平菜单 | [12](desktop-parity-plan.md#p12) |
| 托盘图标常驻、多个托盘、按 ID 获取或移除 | 有 | 部分 | 部分 | Windows 实测两个常驻图标，其他平台依赖桌面服务 | [15](desktop-parity-plan.md#p15) |
| 动态图标、模板图标、提示、左/右键弹出策略 | 部分 | 部分 | 部分 | 提示、图标与按键策略依赖平台 | [15](desktop-parity-plan.md#p15) |
| 悬停、移入移出、双击、鼠标按钮和坐标事件 | 部分 | 部分 | 部分 | 事件种类取决于面板与原生消息 | [15](desktop-parity-plan.md#p15) |
| 应用菜单栏、每窗菜单、通用上下文菜单 | 部分 | 部分 | 部分 | 动态菜单模型与弹出接口，参见[平台表](desktop-api.md) | [15](desktop-parity-plan.md#p15) |
| 子菜单、分隔符、预定义、勾选、图标、快捷键、禁用 | 部分 | 部分 | 部分 | 勾选、子项和快捷键等按目标原生菜单能力提供 | [15](desktop-parity-plan.md#p15) |
| 运行时增删、排序、查询、更新菜单项 | 有 | 待验 | 待验 | TS 菜单模型更新绑定目标，释放时解除绑定 | [15](desktop-parity-plan.md#p15) |

## 3. 事件、IPC 与生命周期

参考 [core](https://v2.tauri.app/reference/javascript/api/namespacecore/)、[event](https://v2.tauri.app/reference/javascript/api/namespaceevent/) 和 [mocks](https://v2.tauri.app/reference/javascript/api/namespacemocks/)。证据见 [会话](../src/serpens/ipc/protocol.py)、[事件与会话回归](../tests/e2e/test_bridge.py)、[调度与资源回归](../tests/e2e/test_runtime.py)。

| 能力 | Windows / Ubuntu | macOS | 说明 | 计划阶段 |
| --- | --- | --- | --- | --- |
| invoke、桥探测、异步、乱序返回、超时和取消 | 有 | 部分 | macOS 已验证命令往返。自有 JSON 协议及类型声明 | [12](desktop-parity-plan.md#p12)、[13](desktop-parity-plan.md#p13) |
| Brownfield、Isolation、按窗口和作用域授权 | 有 | 有 | macOS 已验证主窗口和菜单窗口分别授权及作用域拒绝。权限校验在 Python，见 [IPC 约束](ipc-security.md) | — |
| Python 广播、前端 listen 和取消订阅 | 有 | 待验 | 逐会话匹配 topic 与 filter | [12](desktop-parity-plan.md#p12) |
| 事件确认与背压 | 有 | 待验 | 受未确认事件数量限制 | [12](desktop-parity-plan.md#p12) |
| 前端 once 一次性订阅 | 有 | 待验 | 0.4.0 的 [TypeScript 接口](../packages/api/src/event.ts)复用原有授权。覆盖提前取消、连续到达和异常清理 | [12](desktop-parity-plan.md#p12) |
| 前端 emit、emitTo、按窗口及 WebView 定向 | 部分 | 待验 | 独立收发授权，按文档所属标签定向 | [13](desktop-parity-plan.md#p13) |
| 生命周期 | 部分 | 待验 | Python 插件可收到创建、导航、就绪、关闭等通知 | [13](desktop-parity-plan.md#p13) |
| 前端焦点、移动、尺寸、主题、缩放、关闭请求、拖放、挂起及恢复 | 部分 | 部分 | 16 个系统名称均有订阅契约，原生来源、关闭前最后一次投递有平台限制 | [13](desktop-parity-plan.md#p13)、[14](desktop-parity-plan.md#p14) |
| 资源、二进制和流式 Channel | 有 | 待验 | 有界二进制、图像、文档资源与 Channel | [13](desktop-parity-plan.md#p13) |
| 动态权限查询/请求、文件 URL 转换、回调转换 | 部分 | 待验 | 静态作用域查询，授权请求由插件处理，资源需声明并授权 | [13](desktop-parity-plan.md#p13) |
| 前端 mockIPC、mockWindows、清理与资源 URL 模拟 | 有 | 有 | 前端独立模拟，无法证明系统授权 | [13](desktop-parity-plan.md#p13) |

## 4. 应用与系统集成

参考 [app](https://v2.tauri.app/reference/javascript/api/namespaceapp/)、[image](https://v2.tauri.app/reference/javascript/api/namespaceimage/) 和 [path](https://v2.tauri.app/reference/javascript/api/namespacepath/)。参见 [Python 目录实现](../src/serpens/paths.py)、[能力表](../src/serpens/ipc/authority.py) 和 [系统目录测试](../tests/e2e/test_path_bridge.py)。

| 能力 | Windows / Ubuntu | macOS | 说明 | 计划阶段 |
| --- | --- | --- | --- | --- |
| 应用名、标识符、版本 | 有 | 待验 | 按字段授权 | [12](desktop-parity-plan.md#p12) |
| 应用退出 | 有 | 待验 | 受控退出或 Python AppHandle | [15](desktop-parity-plan.md#p15) |
| 框架版本、包类型、主题、Dock、应用级显示隐藏、浏览器配置清理 | 部分 | 部分 | 当前配置的浏览数据清理需要单独授权，Dock 仅 macOS | [15](desktop-parity-plan.md#p15) |
| 应用数据、配置、缓存、桌面、文档、下载、音乐、视频 | 有 | 部分 | macOS 已验证应用数据目录。目录授权不包含文件读写 | [12](desktop-parity-plan.md#p12) |
| 应用本地数据、日志、资源、运行时、字体、模板、公共、图片和其他基础目录 | 有 | 待验 | 目录因平台而异，不存在时可返回空值 | [15](desktop-parity-plan.md#p15) |
| basename、dirname、join、normalize、resolve、扩展名和路径分隔符等前端工具 | 有 | 待验 | 授权宿主路径运算，采用目标 OS 语义 | [15](desktop-parity-plan.md#p15) |
| 应用图标文件与启动图 | 有 | 待验 | 支持 PNG、ICO、ICNS 图标生成 | [12](desktop-parity-plan.md#p12)、[15](desktop-parity-plan.md#p15) |
| 通用 Image、RGBA、从字节及文件创建、转换与释放 | 有 | 待验 | 文档级句柄，限制尺寸、来源及字节数 | [15](desktop-parity-plan.md#p15) |

## 5. 插件与官方扩展

按 [Tauri 官方插件目录](https://v2.tauri.app/plugin/) 核对 30 项。26 项桌面能力均已有开发入口，移动端 4 项暂缓。以下“部分”表示已实现声明范围，仍受平台、权限或实测范围限制。详见[独立 wheel、命令和授权清单](desktop-plugins.md)与[插件运行机制](plugins.md)。

| 官方插件 | 桌面覆盖 | 对应实现或缺口 | 计划阶段 |
| --- | --- | --- | --- |
| Autostart | 部分 | [`autostart`](desktop-plugins.md) 提供 status、enable、disable | [16](desktop-parity-plan.md#p16) |
| CLI | 部分 | [`cli`](desktop-plugins.md) 提供 schema | [16](desktop-parity-plan.md#p16) |
| Clipboard | 部分 | [`clipboard`](desktop-plugins.md) 提供 read、write、image、paste | [16](desktop-parity-plan.md#p16) |
| Deep Linking | 部分 | [`deeplink`](desktop-plugins.md) 提供 routes、validate | [10](desktop-parity-plan.md#p10)、[16](desktop-parity-plan.md#p16) |
| Dialog | 部分 | [`dialog`](desktop-plugins.md) 提供 open、save、confirm | [16](desktop-parity-plan.md#p16) |
| File System | 部分 | [`fs`](desktop-plugins.md) 提供 read、write、list、mkdir、remove、watch、unwatch | [16](desktop-parity-plan.md#p16) |
| Geolocation | 部分 | [`geolocation`](desktop-plugins.md) 提供 request、position | [16](desktop-parity-plan.md#p16) |
| Global Shortcut | 部分 | [系统快捷键](global-shortcut.md)，Windows 按下事件已测，其他平台依赖原生服务 | [8](desktop-parity-plan.md#p8)、[12](desktop-parity-plan.md#p12) |
| HTTP Client | 部分 | [`http`](desktop-plugins.md) 提供 get、post | [16](desktop-parity-plan.md#p16) |
| Localhost | 部分 | [`localhost`](desktop-plugins.md) 提供 start、stop | [16](desktop-parity-plan.md#p16) |
| Logging | 部分 | [`log`](desktop-plugins.md) 提供 write | [16](desktop-parity-plan.md#p16) |
| Notifications | 部分 | [系统通知](notifications.md)，Windows 安装版已测，其他平台见通知后端限制 | [11](desktop-parity-plan.md#p11)、[12](desktop-parity-plan.md#p12) |
| Opener | 部分 | [`opener`](desktop-plugins.md) 提供 open、reveal | [16](desktop-parity-plan.md#p16) |
| OS Information | 部分 | [`os`](desktop-plugins.md) 提供 info | [16](desktop-parity-plan.md#p16) |
| Persisted Scope | 部分 | [`persistedscope`](desktop-plugins.md) 提供 status、revoke | [16](desktop-parity-plan.md#p16) |
| Positioner | 部分 | [`positioner`](desktop-plugins.md) 提供 position | [16](desktop-parity-plan.md#p16) |
| Process | 部分 | [`process`](desktop-plugins.md) 提供 exit、restart | [16](desktop-parity-plan.md#p16) |
| Shell | 部分 | [`shell`](desktop-plugins.md) 提供 run | [16](desktop-parity-plan.md#p16) |
| Single Instance | 部分 | [`singleinstance`](desktop-plugins.md) 提供 status | [10](desktop-parity-plan.md#p10)、[16](desktop-parity-plan.md#p16) |
| SQL | 部分 | [`sql`](desktop-plugins.md) 提供 execute | [16](desktop-parity-plan.md#p16) |
| Store | 部分 | [`store`](desktop-plugins.md) 提供 get、set、delete、keys | [16](desktop-parity-plan.md#p16) |
| Stronghold | 部分 | [`stronghold`](desktop-plugins.md) 提供 status、get、set、delete、lock | [16](desktop-parity-plan.md#p16) |
| Updater | 部分 | [签名更新](updater.md)，按安装来源限制自更新，macOS 待验 | [9](desktop-parity-plan.md#p9)、[16](desktop-parity-plan.md#p16)、[18](desktop-parity-plan.md#p18) |
| Upload | 部分 | [`upload`](desktop-plugins.md) 提供 upload、download | [16](desktop-parity-plan.md#p16) |
| Websocket | 部分 | [`websocket`](desktop-plugins.md) 提供 connect、send、receive、disconnect | [16](desktop-parity-plan.md#p16) |
| Window State | 部分 | [`windowstate`](desktop-plugins.md) 提供 save、restore | [16](desktop-parity-plan.md#p16) |
| Barcode Scanner、Biometric、Haptics、NFC | 暂缓 | 移动端专项，本轮不承诺 | — |

## 6. 工具链、打包与发行

对照 [Tauri 分发指南](https://v2.tauri.app/distribute/) 与 [配置参考](https://v2.tauri.app/reference/config/)。证据见 [构建与安装验收](release.md)、[运行环境收集](../src/serpens/bundle.py)、[Windows 安装器](../src/serpens/build_windows.py) 和 [Debian 构建器](../src/serpens/build_deb.py)。

| 能力 | Windows | Ubuntu | macOS | 计划阶段 |
| --- | --- | --- | --- | --- |
| npm 及 Python 脚手架、uv、Vue、React、纯 HTML | 有 | 有 | 部分 | [12](desktop-parity-plan.md#p12) |
| 系统 WebView、静态资源、doctor 与 dev | 有 | 有 | 部分 | [12](desktop-parity-plan.md#p12) |
| 开发服务器 HMR、统一调试工具和前端开发代理 | 部分 | 待验 | 待验 | [17](desktop-parity-plan.md#p17) |
| 图标生成、多分辨率转换、构建钩子、外部二进制收集 | 有 | 待验 | 待验 | [17](desktop-parity-plan.md#p17) |
| 携带 Python 环境并验证已安装应用 | 有 | 有 | 待验 | [12](desktop-parity-plan.md#p12)、[18](desktop-parity-plan.md#p18) |
| NSIS 安装、快捷方式、卸载、升级、WebView2 引导 | 有 | 不适用 | 不适用 | — |
| MSI、商店分发、安装包签名 | 部分，MSI | 安装与 | MSIX 构建已测，签名待验 不适用 不适用 | [18](desktop-parity-plan.md#p18) |
| deb、桌面入口和升级 | 不适用 | 有 | 不适用 | — |
| AppImage、RPM、Flatpak、Snap、AUR 等分发 | 不适用 | 待验 | 不适用 | [18](desktop-parity-plan.md#p18) |
| .app、DMG、签名、公证和 App Store | 不适用 | 不适用 | 待验 | [12](desktop-parity-plan.md#p12)、[18](desktop-parity-plan.md#p18) |
| [安装器多语言与许可](windows-installer.md) | 部分，NSIS | 中英文向导及许可摘要 | 部分，本地化入口和首次启动 部分，应用资源与 pkg | [9](desktop-parity-plan.md#p9)、[12](desktop-parity-plan.md#p12) |
| 安装范围选择 | 部分，NSIS | 双范围、MSI | 构建时固定 部分，按分发格式 部分，按安装路径或包类型 | [9](desktop-parity-plan.md#p9)、[12](desktop-parity-plan.md#p12) |
| [文件关联与自定义协议](activation.md) | 部分，NSIS | 已验，MSI | 和 MSIX 待验 待验 待验 | [10](desktop-parity-plan.md#p10)、[12](desktop-parity-plan.md#p12)、[18](desktop-parity-plan.md#p18) |
| 更新清单签名与验证 | 有 | 有 | 待验 | [16](desktop-parity-plan.md#p16)、[18](desktop-parity-plan.md#p18) |
| 原生宿主自动测试 | 有 | 有 | 部分 | [12](desktop-parity-plan.md#p12) |
| 通用 WebDriver、面向应用作者的测试 SDK | 有 | 部分 | 部分 | [17](desktop-parity-plan.md#p17) |

## 验收顺序

按[桌面能力补齐计划](desktop-parity-plan.md)推进。阶段 7–12 优先完成 Global Shortcut、Notifications 及五项安装器能力，阶段 13–18 处理其余桌面缺口。每行末尾的数字链接到具体任务。已有能力继续回归，移动端暂缓。

每次扩展同步修改此表、相应 API 文档与验收用例。尚未通过的平台保持待验或部分支持。
