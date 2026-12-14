# Serpens 桌面能力补齐计划

本计划接续[首版阶段 0–6](implementation-plan.md)，以 `a23566b` 的[桌面能力对照表](tauri-parity.md)为起点。下文描述目标行为，开发版进展单独标注。请勿直接将计划配置用于已发布版本。现有功能状态以对照表为准。

**首批交付两个插件和五项安装器能力。** 在 Windows 11 x64 上先做出一个可安装的演示应用。用户可以选择安装语言和安装范围、查看并接受许可协议、从文件和自定义协议打开应用、用全局快捷键恢复托盘中的窗口，并点击系统通知返回指定页面。随后验证 Ubuntu 24.04 x86_64 的 Wayland、X11 与 macOS 桌面。移动端继续暂缓。

## 开发版进展

- **阶段 7**　已接入[文档清理、UI 调度、定向事件与 Python 服务](plugins.md#开发版的文档生命周期与-python-服务)、安装身份和批量授权。两个插件共用的[联合验收项目](../scripts/build-windows-notifications.py)见阶段 11。
- **阶段 8**　[Windows 快捷键插件](global-shortcut.md)和[托盘恢复示例](../examples/global-shortcut/)可用本地产物安装。[双模式测试](../tests/e2e/test_global_shortcut.py)覆盖独立进程占用、批量回滚、跨窗口隔离、重载与退出释放。阶段 11 在另一应用取得焦点后合成系统按键验证触发。物理键盘长按去重待手测。Windows 仅支持 `Pressed`。其他后端见阶段 12。
- **阶段 9**　[Windows 安装器](windows-installer.md)已接入简体中文、英文、按语言选择许可、基于摘要确认和安装范围选择。已验证当前用户双模式安装及拒绝、修复、回滚和卸载。[安装器流水线](../.github/workflows/windows-installer.yml)已在 Windows Server 2025 [验证两个范围的安装生命周期](https://github.com/joker20020/serpens/actions/runs/49332809358)。Windows 11 的 UAC 交互、跨账户启动仍待验证。
- **阶段 10**　Windows 开发版已接入[文件关联、URL 协议、单实例转发和窗口恢复](activation.md)。[双模式回归](../tests/e2e/test_activation.py)覆盖越权、延迟订阅和重载。[安装验收](../scripts/verify-windows-activation.py)通过系统 Shell 发起文件与 URL 请求，并检查跨版本升级和卸载。
- **阶段 11**　Windows [通知插件](notifications.md)已接入按类别授权、替换、撤回、关闭事件和点击激活。[安装联测](../scripts/verify-windows-notifications.py)覆盖 Vue 与 React、双模式、托盘、快捷键、通知中心、协议、跨版本激活和卸载。交互式 UAC 与跨账户验收单列。
- **阶段 12**　已接入[原生桌面服务和平台构建器](platform-distribution.md)，按环境记录原生结果。
- **阶段 13–15**　提供[事件与资源](ipc-resources.md)、[动态窗口、菜单和托盘](desktop-api.md)及[扩展目录](paths.md)，接口限制按[前端清单](tauri-api-index.md)跟踪。
- **阶段 16**　[23 个独立插件与更新插件](desktop-plugins.md)已接入。加载与授权测试不等同于全部系统交互通过。
- **阶段 17–18**　提供[开发工具、安装与卸载](developer-tools.md)、[测试 SDK](testing-sdk.md)和[多平台分发](platform-distribution.md)。[分项验收记录](desktop-acceptance.md)列出尚未完成的原生、硬件、签名和商店验收。

## 交付顺序

| 阶段 | 交付物 | 前置条件 |
| --- | --- | --- |
| [7](#p7) | 宿主生命周期、定向投递、安装身份和验收样例 | 保持现有项目可运行 |
| [8](#p8) | Global Shortcut 插件 | 7 的 UI 调度和资源回收 |
| [9](#p9) | NSIS 多语言、许可证、安装范围选择 | 7 的安装身份，可与 8 并行 |
| [10](#p10) | 文件关联、协议注册、冷启动和运行中唤醒 | 7 的投递机制和 9 的安装范围 |
| [11](#p11) | Notifications 插件及 Windows 联合验收 | 7 后可开发发送能力，点击激活依赖 9、10 |
| [12](#p12) | Ubuntu、macOS 的首批功能与现有宿主复验 | 8–11 的接口契约，原型可提前验证 |
| [13](#p13) | IPC、资源、事件与前端测试接口 | 7 |
| [14](#p14) | 多窗口、WebView、DPI 与窗口事件 | 13 的资源和事件 |
| [15](#p15) | 原生菜单、托盘、应用信息、路径和图像 | 13、14 |
| [16](#p16) | 其余桌面插件与已有插件补全 | 按插件分别依赖 10、13–15，更新安装依赖 18 的目标包 |
| [17](#p17) | 开发工具、构建流程和应用测试套件 | 13，窗口驱动测试依赖 14 |
| [18](#p18) | 完整发行格式、签名和升级 | 9、10、12、17，逐格式验收 |

阶段编号用于跟踪依赖和提交，不绑定版本号。每阶段先提交能复现缺口的测试，再提交实现、示例及文档。首批完成以阶段 11 的 Windows 验收和阶段 12 的各平台结果分别判定，无需等待其他桌面插件全部完成。

<a id="p7"></a>

## 阶段 7　共用能力与测试底座

1. 扩展 [PluginContext](../src/serpens/plugins.py)、[AppHandle](../src/serpens/app.py) 和 [Session](../src/serpens/ipc/protocol.py)。插件可向 UI 线程提交原生操作，以会话为单位登记清理函数，向指定会话投递事件。复用现有队列上限、取消和确认机制。导航、关窗、初始化失败和进程退出都要回收资源，重复清理无副作用。
2. 原生回调先回到宿主线程，由宿主确定调用窗口、文档和订阅。保留现有 [exact-set 与 deny 优先规则](ipc-security.md)。命令、接收事件和系统授权分别判定。插件安装不修改窗口授权。Python 可以直接使用插件服务，前端通过类型化封装调用同一服务。
3. 在 [配置](../src/serpens/config.py)和[构建清单](../src/serpens/bundle.py)中区分稳定的应用身份、版本化载荷、目标平台和实际安装范围。保持旧 `app.id`、数据目录和快捷方式兼容。需要平台专用标识时提供显式配置。外部启动入口在升级后仍应指向生效版本。
4. 基于[现有托盘示例](../examples/tray-menu/)增加集成样例。主窗口可以注册指定快捷键、发送指定类别的通知并处理打开请求，菜单窗口只能执行已授权的菜单动作。为两个插件各建独立 wheel、插件描述、TypeScript 绑定和契约测试。继续用 `uv` 管理依赖，用本地 wheel 与 `npm pack` 产物测试 CLI 安装和打包。

**验收**　两种 IPC 模式都要证明同名窗口重建后旧回调失效。菜单窗口越权时原生调用次数为零。重复 100 次注册、导航、关闭后，宿主记录的订阅、挂起请求及原生资源回到初值。旧模板不增加任何系统权限，原有 notes 和 updater 插件继续通过回归。

### 两个插件的权限测试样例

以下是拟加入集成样例的最小授权片段。应用另行声明动作 `restore` 和通知类别 `reminder`。测试先从空授权开始，再逐条加入。仅有下列规则时，主窗口可以注册和监听恢复动作、发送提醒，但不能主动请求系统通知权限、监听通知点击或注销其他窗口的注册。关闭文档时宿主仍须自动清理。

```toml
[[capabilities]]
windows = ["main"]
platforms = ["windows", "linux", "macos"]
origin = "app"

[[capabilities.grants]]
permission = "shortcuts:register"
allow = ["restore"]

[[capabilities.grants]]
permission = "shortcuts:listen"
allow = ["restore"]

[[capabilities.grants]]
permission = "notifications:send"
allow = ["reminder"]
```

单项作用域使用 `exact-set`，分别读取 `action` 和 `category`。开发版进程内批量命令可用 `each-of`，快捷键注册和注销读取 `actions`。批量注册与全部注销须由宿主逐项核对权限及所有权，不能仅授权一个集合名称就放行内部所有动作。先测试中间一项被拒绝时原生调用次数为零，再测试原生注册中途失败时回滚。

<a id="p8"></a>

## 阶段 8　Global Shortcut

参考 [Tauri Global Shortcut](https://v2.tauri.app/reference/javascript/global-shortcut/)。开发版在 `plugins/global-shortcut/` 提供 `serpens-global-shortcut`，插件 ID 为 `shortcuts`。前端包为 `@serpens-app/plugin-global-shortcut`。

| 任务 | 设计与验收 |
| --- | --- |
| 注册与查询 | 提供 `register`、`isRegistered`、`unregister`、`unregisterAll` 及 Python 对应方法。查询仅反映调用方拥有的注册。验证单个、批量、重复注册和释放后重新注册 |
| 组合键 | 统一修饰键顺序、别名和 `CommandOrControl` 映射。应用在清单中声明动作 ID 与允许的组合键。前端不得用任意字符串改写映射。无效、重复、平台保留或占用分别返回可处理的结果 |
| 权限与所有权 | `shortcuts:register`、`shortcuts:query`、`shortcuts:unregister`、`shortcuts:listen` 按动作 ID 授权。批量请求逐项授权后才调用原生接口。任一注册失败只撤销本批新增项目。全部注销只影响调用方拥有且获准注销的项目 |
| 事件 | 返回注册 ID、动作 ID、实际组合键和按下或释放状态，支持抑制重复。按原生后端公布可用状态。订阅与注册之间不得丢失首次触发，注销后的迟到事件应丢弃 |
| 生命周期 | 页面注册随会话结束释放。Python 应用级注册可在主窗口隐藏时继续工作，退出时释放。由应用选择恢复主窗口或弹出菜单，插件不隐式授予窗口控制权限 |

Windows 先用 [RegisterHotKey](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-registerhotkey) 与 `WM_HOTKEY` 验证失焦触发，注册归属稳定的宿主消息接收端。单独验证释放事件的原生实现，只有按下信号时明确报告限制。若调用方要求完整按下和释放语义，缺少能力时返回不支持。

**验收**　在另一应用处于前台、Serpens 最小化到托盘时，用真实按键触发一次且只触发一次。用第二个进程占用同一组合键，验证冲突、批量回滚、退出释放。分别验证跨窗注销被拒绝、重载后可重新注册、应用退出后第二个进程可立即取得组合键。注入回调只验证事件路由，不能代替系统级按键测试。

<a id="p9"></a>

## 阶段 9　安装语言、许可协议与安装范围

参考 [Tauri Windows 安装器](https://v2.tauri.app/distribute/windows-installer/)和[打包配置](https://v2.tauri.app/reference/config/)。将 [build_windows.py](../src/serpens/build_windows.py) 内的配置解析、NSIS 页面生成和系统注册拆开。保留现有 WebView2 引导、快捷方式选择、完成后启动和失败回滚。

下列 TOML 已在 Windows 开发版接入。已有窗口激活还需配置 `[app.activation]`，其 `single_instance` 默认为 `false`。语言、文件类型、协议和路径都来自应用项目。旧项目省略新配置时，保持当前用户安装、现有界面语言、无许可页和无关联。

```toml
[build.windows.installer]
languages = ["zh-CN", "en-US"]
default_language = "zh-CN"
show_language_selector = true
install_mode = "both"

[build.license]
default = "licenses/en.txt"
localized = { "zh-CN" = "licenses/zh.txt" }
require_acceptance = true

[[build.file_associations]]
id = "note"
extensions = ["snote"]
name = "Serpens Note"
mime = "application/x-serpens-note"
icon = "icons/note.ico"

[[build.protocols]]
id = "open-note"
schemes = ["serpens-notes"]
hosts = ["open"]
```

| 子任务 | 实现要求 | 验收标准 |
| --- | --- | --- |
| 9.1 多语言 | 先交付简体中文和英文，提供自定义翻译入口。覆盖安装、组件、快捷方式、WebView2 提示、错误、完成和卸载。优先级为本次显式选择、已保存选择、系统语言、项目默认值 | 首装切换语言、系统语言不匹配、修复、升级、卸载和静默运行结果一致。缺失默认语言、无效语言或缺失必需翻译在构建时报错 |
| 9.2 许可证 | 按语言选择本地 UTF-8 许可文本，无对应译文时回退到默认文件。区分随包附带与必须接受。记录协议版本和内容摘要。构建时校验文件可读、非空且位于项目资源范围内 | 拒绝或取消不写入安装状态。要求接受时，静默首装须明确接受对应摘要。升级内容变化后重新确认，旧同意记录不得自动套用。测试中文、空格路径、缺文件和文本转义 |
| 9.3 安装范围 | `currentUser` 为默认，使用本地应用目录和 HKCU。`perMachine` 使用 Program Files、HKLM 和公共快捷方式。`both` 在安装时选择。仅在需要机器级写入时请求提升，启动应用时恢复普通用户身份 | 标准用户安装不弹提升提示。选择全机安装后验证同意、拒绝及第二账户启动。用户数据按账户隔离。静默双范围首装缺少范围须给出明确错误 |
| 9.4 升级与卸载 | 同步修改[更新插件](../plugins/updater/src/serpens_updater/install.py)对活动安装的识别，兼容旧版仅 HKCU 的记录。升级沿用原范围、语言和快捷方式，静默更新无法取得许可或提升时保留旧版并提示交互安装 | 两种范围都跑首装、覆盖升级、同版修复、失败回滚、卸载。发现不同范围的既有安装时停止并给出迁移指引。卸载保留个人数据及其他安装拥有的注册 |

保留现有静默开关 `/S`，开发版已增加 `/SERPENS-LANG=<语言>`、`/SERPENS-SCOPE=currentUser|perMachine` 和 `/SERPENS-ACCEPT-LICENSE=<摘要>`。构建产物旁输出各语言对应的协议摘要，供自动部署核对。范围值必须属于构建时允许的集合。未知语言、范围冲突、未接受协议和提升被拒绝分别给出可区分的失败结果。

先为 [NSIS 生成测试](../tests/contracts/test_windows_installer.py)和[更新测试](../tests/contracts/test_updater.py)补充旧清单兼容与非法设置用例，再用真实 NSIS 编译。在隔离的 Windows 测试机上扩展[安装验收脚本](../scripts/verify-windows-install.ps1)。交互流程核对向导和取消路径，静默流程核对退出码、文件、注册记录和日志。

<a id="p10"></a>

## 阶段 10　文件关联、协议与启动事件

参考 [Tauri Deep Linking](https://v2.tauri.app/plugin/deep-linking/) 和 [Windows 默认应用机制](https://learn.microsoft.com/windows/apps/develop/windows-integration/default-apps-platform)。将安装时的系统声明和运行时的事件接收分开。应用可单独启用文件关联或协议。

| 子任务 | 实施内容 | 验收标准 |
| --- | --- | --- |
| 10.1 文件关联 | 校验扩展名、类型 ID、名称、MIME 和图标。Windows 按安装范围登记应用专属 ProgID、图标、打开命令和“打开方式”候选，遵循用户默认应用选择 | 从资源管理器打开含空格、Unicode 和多个点的文件，验证多文件、文件已删除及不支持的扩展名。注册只提供打开入口，页面读取文件还须独立授权 |
| 10.2 自定义协议 | 校验 scheme、允许的主机和路由，拒绝重复、保留协议与其他应用拥有的冲突项。把原始 URI 作为独立参数传给宿主，限定长度和允许的操作 | 从系统启动合法链接，核对编码、参数和目标页面。未知主机、非法编码、超长输入及形似 CLI 选项的值不会触发业务命令或内部诊断 |
| 10.3 激活分发 | 扩展 [installed_main](../src/serpens/__main__.py)。分离框架维护参数与外部数据。按应用、用户和会话实现可选单实例转发。将文件、链接、通知操作统一封装为带请求 ID 的启动事件 | 冷启动等文档握手和订阅就绪后再交付。热启动转发给原实例，隐藏时按应用策略恢复。并发启动、重复投递、窗口重载和队列溢出都有明确结果。用户主动两次打开同一文件仍算两次 |
| 10.4 升级和清理 | 保存本次安装管理的注册项和目标。升级按新旧清单增删，确认新载荷可启动后提交。卸载仅清理仍由本安装持有的条目 | 版本 A 到 B 增删关联与协议。中途失败时旧版入口正常。用户改选默认应用或第三方接管后，卸载不还原或删除他人的设置 |

前端按事件种类和路由 ID 单独订阅。只有授权窗口可以读取初始事件和后续事件。事件按请求 ID 去重并设置队列上限、过期和确认机制。通知点击传递已登记的动作 ID，网页不能把任意启动参数转换成 Python 调用。日志仅记录类别、处理结果和请求 ID。

<a id="p11"></a>

## 阶段 11　Notifications 与 Windows 联合验收

参考 [Tauri Notifications](https://v2.tauri.app/plugin/notification/) 和 [Windows 应用通知](https://learn.microsoft.com/en-us/windows/apps/develop/notifications/)。开发版在 `plugins/notifications/` 提供 `serpens-notifications`，插件 ID 为 `notifications`，前端包为 `@serpens-app/plugin-notifications`。

1. **权限**　提供 `isPermissionGranted`、`requestPermission` 和可区分允许、未决定、拒绝、不可查询及不支持的状态查询。只有显式用户操作才触发系统授权请求。框架拒绝时不得弹系统提示。不能查询时保留未知状态。
2. **发送**　提供 `sendNotification` 与 Python 对应方法，支持标题、正文、应用内图标、类别、通知 ID 和动作 ID。清单限定可用类别、图标资源和动作。限制字段长度、发送频率及队列容量。按平台能力提供替换、撤回、关闭和点击回调。区分请求已提交、系统拒绝和可确认的展示结果。
3. **权限映射**　将 `notifications:status`、`notifications:request`、`notifications:send`、`notifications:cancel` 和 `notifications:listen` 分开，按类别授权。取消操作还要校验所有者。页面只能接收获准类别和动作的事件。
4. **应用身份**　先在 Windows 完成安装版原型，验证稳定的应用标识、名称、图标、通知激活注册与移除。分别测试有无开始菜单快捷方式。若后端依赖特定身份注册，在构建诊断中说明条件。开发模式单列诊断，安装版通过系统通知中心验证。
5. **点击激活**　复用阶段 10 的启动事件。验证前台、托盘隐藏、进程已退出、原窗口已销毁和应用已更新五种状态。通知载荷中的过期动作不执行。没有有效目标时由应用决定是否恢复主窗口，禁止转发给无权窗口。

**Windows 联合验收**　用本地生成的 Vue、React 应用各完成一次端到端演示。两种 IPC 模式均执行以下路径，原生通知中心和组合键操作保留真实桌面验收记录。

- 从无旧版本的标准用户环境开始，分别选择中文当前用户和英文所有用户安装，交叉复测语言与范围。验证拒绝许可、取消提升、静默缺参和断网条件下已有 WebView2 的启动。
- 打开关联文件，最小化到托盘，在另一应用中触发全局快捷键，发送通知并点击恢复。退出后通过协议和通知分别冷启动。确认内容、目标窗口、事件次数及会话状态。
- 从旧版升级，复测快捷键、文件、协议和通知。模拟安装中断后验证旧版仍可启动。卸载后检查安装记录、快捷方式、关联、协议与通知身份，确认其他应用和用户数据未受影响。

<a id="p12"></a>

## 阶段 12　Ubuntu 与 macOS 首批能力

按平台独立报告。选择具体原生绑定前，先做可运行的最小原型，确认其可随 uv 环境打包、无需 pywebview。将不可用的系统服务、用户拒绝和框架尚未实现分别记录。

| 能力 | Ubuntu 24.04 | macOS |
| --- | --- | --- |
| 快捷键 | X11 用原生快捷键注册，验证修饰锁定键与冲突。Wayland 通过 [GlobalShortcuts 门户](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.GlobalShortcuts.html)探测服务、绑定、用户更改、激活及会话关闭。记录实际组合键 | 先验证系统热键注册与 AppKit 主循环协作，再验证 Command 映射、保留组合键、按下与释放、退出清理 |
| 通知 | 依照[桌面通知规范](https://specifications.freedesktop.org/notification-spec/latest/)探测服务与动作，验证服务重启、无动作支持和用户关闭。单独验证可冷启动的激活路径 | 用带稳定 Bundle ID 的 .app 验证 [UserNotifications 授权](https://developer.apple.com/documentation/usernotifications/asking-permission-to-use-notifications)、通知动作、拒绝、设置变更与重新启动 |
| 多语言与许可证 | [deb 构建器](../src/serpens/build_deb.py)输出本地化桌面元数据和许可证文件。需要交互确认时设计应用首次运行流程，单列其与安装期确认的差异 | 提供本地化应用资源和许可证。需安装时确认的项目在阶段 18 用带向导的安装包验证 |
| 安装范围 | deb 按系统包管理器范围验收。用户级独立分发走阶段 18 的 AppImage，分别检查数据与卸载边界 | 分别验收用户和系统 Applications 目录的启动、权限和更新，记录分发格式可用的选择方式 |
| 文件与协议 | 注册桌面入口、MIME 类型、`x-scheme-handler` 与适当的文件或 URI 参数。验证桌面数据库刷新、升级和卸载 | 通过应用包声明文档类型、URL 类型，使用 AppKit 打开事件验证 Finder、链接及运行中激活 |
| 既有能力复验 | 在 Wayland 与 X11 分别测托盘服务有无、实际右键、焦点、窗口拖动、缩放、图标与位置限制 | 先构建含 Python、PyObjC、插件和静态资源的最小 .app。补测 Vue、React、HTML、doctor、dev、命令乱序与取消、背压、订阅和 once、重载、窗口状态、目录、菜单项及退出清理 |

**验收**　Ubuntu 两种显示后端分别记录真实桌面环境和服务版本。macOS 记录系统版本与 CPU 架构，不能从单一运行器推断另一架构。每个平台都跑 Brownfield、Isolation 的允许与拒绝，以及应用退出后的清理。无门户或无通知服务时验证可诊断的降级，缺少真实成功路径时保留“部分”或“待验”。安装格式没有向导时，不把附带许可证或本地化应用名记为安装器交互已完成。

<a id="p13"></a>

## 阶段 13　IPC、资源与事件

覆盖[前端清单](tauri-api-index.md)的 `core`、`event`、`mocks` 和内置事件。保持 `invoke`、`listen`、`once` 的现有用法与两种模式的授权语义。

- 在阶段 7 的定向投递上增加 `emit`、`emitTo`、事件来源和目标类型。分别授权发送与接收，限制可选目标，保留主题过滤、取消订阅、确认和背压。系统事件使用保留命名空间。
- 为插件监听、回调转换、文档资源、二进制和 Channel 提供有界传输、取消、释放及异步清理。增加能力查询和系统授权请求，用户同意仍受应用静态授权约束。文件 URL 转换仅接受已经授权的资源。
- 补充宿主探测、模拟 IPC、模拟窗口、资源 URL 与清理接口。将 16 个内置事件逐个建测试，生命周期和挂起恢复本阶段接入，窗口与拖放源由阶段 14 接入。

**验收**　两个窗口、三个文档实例分别验证定向收发、跨窗拒绝、旧订阅失效、事件顺序、超限返回、流中断和清理。使用同一断言比较 mock 与真实 WebView 的业务结果。原生事件必须再由系统操作触发验收。

<a id="p14"></a>

## 阶段 14　窗口、WebView 和显示器

覆盖 `window`、`webview`、`webviewWindow` 与 `dpi` 的桌面项。

| 任务 | 验收标准 |
| --- | --- |
| 动态创建、枚举、按标签查找、当前及焦点窗口、父子关系、每窗多个 WebView | 新窗口只能从获准配置创建。验证标签冲突、父窗退出、重挂、独立位置和缩放、隐藏、清浏览数据。旧句柄不能操作新实例 |
| 逻辑与物理坐标、尺寸、缩放、光标位置、显示器枚举、居中、边界约束和拖动缩放 | 验证不同缩放、负坐标、切屏和显示器拔出。真实按键拖动及边缘缩放可用，无法指定位置的平台报告限制 |
| 标题、装饰、按钮、可用性、焦点、置顶置底、任务栏、工作区、全屏及标题栏风格 | 每个设置和可读状态对照原生结果。验证无边框窗口恢复、切屏全屏、取消关闭、超时、强制销毁与应用退出 |
| 主题、背景、阴影、透明、平台特效、角标、叠加图标、进度、请求注意和内容保护 | 分后端验证设置、撤销和不支持结果，记录实际桌面效果。自绘标题栏满足键盘和焦点要求 |
| 光标抓取、形状、位置、隐藏、穿透以及平台窗口事件 | 对照清单核验创建、移动、缩放、主题、焦点、关闭、销毁、拖入、悬停、投放和离开事件。失焦、异常退出后释放捕获 |

<a id="p15"></a>

## 阶段 15　菜单、托盘与系统接口

覆盖 `menu`、`tray`、`app`、`path`、`image`。保留现有静态托盘配置及 Python 回调。

1. 同一菜单模型支持应用菜单、窗口菜单、上下文菜单和托盘菜单。实现子菜单、分隔符、预定义、勾选、图标、禁用、快捷键、增删排序、查询及更新。验证动态修改、键盘操作、复用和释放，区分应用内加速键与全局快捷键。
2. 托盘支持常驻、多实例、按 ID 查找与移除、动态或模板图标、标题提示、鼠标按钮策略、双击、悬停和坐标。以[独立托盘窗口](windows-and-tray.md)复测失焦关闭、Esc、原生回退、面板重启和多屏边界。
3. 增加框架版本、包类型、是否支持多窗口、应用显示隐藏与退出、主题、Dock、配置存储枚举和清理。完善目录映射、资源与外部程序解析、路径拼接和规范化。按目标系统测试根目录、网络路径、非 ASCII 文件名和不存在的目录。
4. 提供从字节、已授权文件和 RGBA 生成的图像资源、大小查询和释放。验证长度、尺寸、无效数据及不同 DPI 图标。反复替换图标后原生句柄不得持续增长。

<a id="p16"></a>

## 阶段 16　剩余桌面插件

Global Shortcut 与 Notifications 单独按阶段 8、11、12 验收。其余 24 个桌面插件按下表分批交付。阶段 10 的文件、协议和激活能力需复用到公开插件。每个插件独立声明适用平台、权限、依赖、生命周期和测试，附 Python 示例及适用的 TypeScript 入口。

| 批次 | 官方条目 | 最低验收 |
| --- | --- | --- |
| 16.1 应用启动 | CLI、Single Instance、Deep Linking、Autostart、Process | 已安装应用解析业务参数并转发二次启动。测试协议冷启动和热启动、登录自启开关、退出与重启，拒绝非法参数 |
| 16.2 桌面交互 | Dialog、Clipboard、Opener、Positioner、Window State | 测试对话框选择和取消、文本与图片往返、授权打开和定位、屏幕边缘及相对定位、跨显示器保存和恢复 |
| 16.3 本地数据 | File System、Persisted Scope、Store、SQL、Stronghold | 验证目录读写与监听、授权持久化及撤回、键值通知、数据库迁移回滚、保管库锁定与恢复。持久化授权不得扩大现有权限 |
| 16.4 通信 | HTTP Client、Upload、Websocket、Localhost | 使用本地测试服务验证允许目标、拒绝目标、重定向、上传下载进度、取消、断线重连和关闭。可选本地服务只提供已配置的静态资源 |
| 16.5 系统与维护 | OS Information、Geolocation、Logging、Shell、Updater | 验证系统信息范围、定位同意与拒绝、日志轮转、受限外部程序和子进程清理。更新插件覆盖两种 Windows 范围、Ubuntu 和可更新的 macOS 产物，验证签名、版本和失败恢复 |

<a id="p17"></a>

## 阶段 17　工具链与测试 SDK

扩展 Python CLI、npm CLI 和脚手架。开发服务器和 HMR 仅在显式开发配置下启用，生产包只加载构建资源。补齐调试工具、图标生成、多分辨率转换、构建前后钩子、外部程序和资源收集。提供应用作者可复用的测试 SDK、WebDriver 接入和原生测试适配说明。

**验收**　Vue、React 和纯 HTML 均用本地发行产物从空目录创建。模板不携带虚拟环境，用户执行 `uv sync` 后测试开发、诊断、构建与安装。验证钩子失败停止构建、漏收资源报告、开发服务器离线和生产包独立启动。按后端记录能否驱动真实系统 WebView。

<a id="p18"></a>

## 阶段 18　发行与升级

| 平台 | 交付顺序 | 验收标准 |
| --- | --- | --- |
| Windows | NSIS 回归、MSI、安装包签名、商店打包 | 按格式复核五项安装器能力、快捷方式、WebView2、普通用户和管理员升级、卸载及干净机器启动。离线分别验证已装运行时与缺失运行时的处理 |
| Ubuntu 与其他 Linux 发行格式 | deb 回归、AppImage、RPM、Flatpak、Snap、AUR 配方 | 按格式在匹配系统测试依赖、入口、权限、关联和升级。RPM 与 AUR 使用目标发行版验证，不能用 Ubuntu 的 deb 测试替代 |
| macOS | 完善 .app、DMG、需要安装向导时的 pkg、签名、公证、App Store | 验证 Python 环境搬迁、动态库、离线启动、文件与协议、通知身份、升级和回滚。按架构保留结果。签名、公证、商店提交分别记录证据 |

每种格式记录运行时来源、应用身份、安装范围、升级责任方和是否允许应用内更新。系统包管理器或商店负责更新时，明确禁用冲突的自更新路径。签名凭据与本地发布文件继续排除在仓库外。

## 每批完成条件

- [ ] 在[桌面能力表](tauri-parity.md)找到对应阶段，列出本批平台、预期行为、拒绝条件和原生测试。包含多个操作的行按已验收子项拆分，剩余缺口继续保留。
- [ ] 核对 [API 明细](tauri-api-index.md)中的原始 276 个缺失名称和 8 个受限名称。模块归属按上文分配，逐项记录 Serpens 对应入口或平台限制。运行[声明检查脚本](../scripts/check-tauri-api.mjs)并另行验证功能语义。16 个内置事件单独验收。
- [ ] Python 契约、TypeScript 类型与行为、实际 WebView、打包后测试分别留证。对受权限控制的接口，在 Brownfield 和 Isolation 下都测试允许、拒绝、撤销、故障恢复和退出清理。
- [ ] 记录提交号、系统与架构、桌面后端、IPC 模式、安装范围、依赖版本、命令、结果和人工复核项。未运行、跳过和仅模拟成功的项目不得标记为原生通过。
- [ ] 同步更新配置、开发、权限、插件与打包文档、示例和中英文 README。分批提交到 main。公开发布与商店上架单独安排。
