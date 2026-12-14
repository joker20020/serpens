# Serpens 首版分阶段实现计划

> 本文保留各阶段的设计目标、实施顺序及验收标准。实际代码入口和执行结果见下表。

**目标**　在投入插件和打包工具开发前，先用真实系统 WebView 证明两种 IPC 模式能完成业务往返，并且权限判定在三个承诺环境中一致。

**架构**　Python 核心拥有窗口会话、命令路由和最终权限裁决。Windows 使用 Win32、COM 和 WebView2，Ubuntu 使用 PyGObject、GTK 4 和 WebKitGTK。JS SDK 对两种模式公开相同接口，Isolation 在上行路径增加独立策略帧和认证信封。

**技术栈**　CPython、JavaScript ES 模块、原生 WebView 消息接口、Web Crypto、Python 侧成熟的 AES-GCM 实现、pytest。应用在各目标平台的项目虚拟环境内开发和构建。

**依据**　[Serpens 架构设计，特别是第 4、8、9、11 节](architecture.md)。

## 实施进度

| 阶段 | 已交付的代码及证据 |
| --- | --- |
| 0 测试底座 | [真实桌面探测与逐用例报告](../tests/e2e/conftest.py)，包括错误后端的负向检查 |
| 1 Brownfield | [原生命令、事件与重载回归](../tests/e2e/test_bridge.py)，覆盖三个桌面环境 |
| 2 Isolation | [认证信封契约](../tests/contracts/test_isolation.py)及同一桥接套件中的隔离帧用例 |
| 3 权限对照 | 两种模式共用窗口能力表。桌面回归验证窗口、集合、订阅、策略拒绝与会话撤销。当前开发入口使用本地静态产物，开发服务器来源属于设计预留 |
| 4 运行时 | [乱序完成、取消、窗口代理和资源回收](../tests/e2e/test_runtime.py)，并提供 uv 模板、dev、doctor |
| 5 扩展 | [真实插件与进程回归](../tests/e2e/test_extensions.py)，覆盖授权、崩溃后新任务与退出清理 |
| 6 发行 | 两种 Windows 安装器和两种 Ubuntu deb 已通过安装、升级验证。干净 Windows 11 x64 环境的断网启动仍待验收 |

各环境的执行命令和证据见[发行与验收](release.md)。

## 后续桌面能力

开发版扩展到 macOS 桌面，移动端暂缓。按[Tauri 2 桌面能力对照](tauri-parity.md)逐项记录缺口与验收条件，使用[自定义托盘窗口](windows-and-tray.md)检验标题栏、菜单、生命周期和跨窗口权限。

| 领域 | 下一步验收依据 |
| --- | --- |
| 窗口 | 对照[接口清单](tauri-api-index.md)补齐尺寸与显示器接口。验证多显示器、不同缩放、工作区边界和平台不支持时的明确反馈 |
| 菜单 | 为应用菜单和托盘提供统一菜单项模型。验证禁用、快捷键、动态修改和窗口关闭时的清理 |
| 事件 | 先验证一次性订阅的重入与清理，再验证按标签发送、发送和接收的独立授权及已销毁窗口的行为 |
| 系统集成 | 对话框、剪贴板和通知需验证系统取消、权限拒绝和宿主关闭时撤销未完成的请求 |
| 插件 | 对照官方插件逐项记录平台声明、作用域、运行时资源清理与打包后验收结果 |
| 打包 | 在 macOS 分别验收开发宿主、可离线启动的 .app、DMG、签名及公证。Windows 和 Ubuntu 保持安装升级与卸载回归 |

## 范围与依赖

- 首版为 Windows 11 x64、Ubuntu 24.04 x86_64。Ubuntu 分别使用原生 Wayland 与 X11 桌面会话，记录 GTK 实际显示后端。
- 阶段 0 → 1 → 2 → 3 构成首个里程碑。达到里程碑后，阶段 4 扩展运行时；阶段 5 的插件任务和 worker 任务可独立推进；阶段 6 验收安装包。
- 前期固定使用一个小应用和同一份能力配置。它先以内置处理函数提供 notes.read 和 notes.changed，阶段 5 再迁移为独立 wheel。这样第一次验证权限时无需预先完成插件加载器。
- 本计划中的文件名、测试入口和工件格式为实施建议。每项任务先加入能区分正确与错误行为的测试，观察预期失败，完成实现后运行该项及前序回归，再提交该项变更。

## 文件与接口分工

| 仓库位置 | 所属工作 |
| --- | --- |
| `src/serpens/host/` 中的 `windows.py`、`linux.py`、`macos.py` 及共享的 `webkit.py` | 原生窗口、来源和导航观察、会话收发、隔离帧引导。 |
| `src/serpens/ipc/protocol.py`、`authority.py`、`isolation.py`（同目录） | 消息模式、能力编译与裁决、认证信封。宿主调用 `dispatch(peer, message)`，其中 peer 由宿主生成。 |
| `examples/notes/sdk/bridge.js`、`examples/notes/frame/frame.js` | invoke、listen、取消与握手；独立构建的隔离策略。 |
| `examples/notes/`、`tests/e2e/`、`tests/contracts/` | 双窗口示例、真实宿主测试和可独立运行的协议／权限测试。 |
| `src/serpens/runtime.py`、`resources.py`、`plugins.py`、`worker.py`（同目录） | 状态与调度、资源所有权、插件生命周期、工作进程管理。 |
| `src/serpens/__main__.py`、`src/serpens/bundle.py`、`src/serpens/templates/` | init、dev、doctor、build、默认模板和两端发行物。 |

## 六组验证环境与取证

| 真实桌面环境 | 阶段 1 | 阶段 2 | 阶段 3 和阶段 6 |
| --- | --- | --- | --- |
| Windows 11 x64，WebView2 | Brownfield | Isolation | 两种模式分别运行 |
| Ubuntu 24.04 x86_64，GTK Wayland | Brownfield | Isolation | 两种模式分别运行 |
| Ubuntu 24.04 x86_64，GTK X11 | Brownfield | Isolation | 两种模式分别运行 |

每次运行记录源码版本、OS、CPU、Python、WebView 版本、实际显示后端、配置模式、宿主实际启用的模式、用例、预期／实际判定、处理函数调用次数和页面收到的结果。以请求 ID 串联页面与核心记录。仅记录判定和关联信息，密钥及笔记正文不进入报告。缺少真实桌面、依赖或匹配的显示后端时，该格记为“未验证”。协议单测可在任一平台执行；六格验收使用实际 WebView。

## 阶段 0 · 建立能辨别真假通过的测试底座

- 在 `examples/notes/` 建立 main、settings 两个窗口及固定数据。main 可读 personal 中的笔记 42 并订阅其变更，private 显式拒绝；settings 无笔记权限。对每个请求分别记录“策略决定、核心授权、处理函数进入、页面交付”。
- 在 `tests/e2e/conftest.py` 提供 pytest 参数 `--ipc-mode`、`--desktop`（windows、wayland、x11），以及报告输出。启动项目 .venv 中的测试宿主，核对实际 OS、架构、图形后端和引擎。测试驱动通过真实页面触发操作，观察端只能记录。
- 在 `tests/contracts/test_authority.py` 定义默认拒绝、匹配 allow 和 deny 优先的输入表。先运行 `python -m pytest tests/contracts/test_authority.py -q`，再实现最小解析和判定。

**验收**　三组环境均有探测记录。故意指定错误显示后端时运行报告明确失败。授权单测能区分 personal、private 和 settings。将拒绝样例的期望改成允许会导致测试失败。

## 阶段 1 · Brownfield 真实原生桥

- 建立 `tests/e2e/test_bridge.py`。实现 Windows STA 消息循环、WebView2 收发，以及 Ubuntu 的 GTK 主循环、消息 handler 和绑定会话的待决 receive。适配器根据原生导航和窗口记录产生 peer；通过已提交的可信顶层文档握手。
- 实现 JS 的 `invoke(command, args)`、`listen(topic, filter, callback)` 及取消订阅。验证读取笔记、订阅确认、一次定向变更、取消确认，以及两个并发请求以相反顺序完成时各自匹配正确结果。
- 实现最小范围的真实权限分派。分别在 main、settings 触发同一命令，并覆盖未授权集合、未获订阅权限、外部导航和重载中的迟到回复。将“命令级拒绝的处理函数进入次数为零”与“已经进入处理函数但查询不到对应集合记录”作不同断言。

**验收**　在每个对应桌面运行 `python -m pytest tests/e2e/test_bridge.py --ipc-mode=brownfield --desktop=<desktop>`。默认配置和显式 Brownfield 均得到预期结果；页面实际收到笔记及授权事件；被拒窗口取得零条受保护数据，旧会话结果不会交给新页面。三组全部通过。

## 阶段 2 · Isolation 的引导与首次端到端往返

- **先验证最难的假设。** 在两种原生宿主分别实现一个仅负责加载独立隔离产物的原型。宿主识别其创建的具体帧和文档，通过主页面不可读取的引导路径建立会话密钥。验证沙箱及 CSP 生效、策略可用 Web Crypto，以及导航后旧帧销毁。记录每端使用的原生接口及其文档身份保证。
- 在 `tests/contracts/test_isolation.py` 建立合法、认证失败、重复和过期信封夹具。实现 `IsolationChannel.open(envelope)`，绑定版本、窗口、会话、方向和序号。使用成熟库实现 AES-GCM，明确同一密钥下 nonce 唯一，认证成功后才更新接收状态。
- 在 `tests/e2e/test_bridge.py` 先验证引导失败时业务桥关闭，再接上阶段 1 的同一页面与同一能力表。启用应用级配置；上行 invoke、subscribe、unsubscribe、cancel 和 Ubuntu receive 均须认证。下行结果和事件继续投递到原页面会话。

**验收**　三组桌面分别运行 `python -m pytest tests/e2e/test_bridge.py --ipc-mode=isolation --desktop=<desktop>`。每组都完成一次真实命令、订阅、事件和取消订阅。独立引导的证据须说明密钥从何处交付及为何主文档无读取路径，另测策略资源缺失与握手失败。业务处理次数均为零，实际模式保持 Isolation。任一适配器无法建立可验证的私有引导时，在该端解决引导设计并重测，保留成功平台的结果。

## 阶段 3 · 两种模式的权限对照验收

- 在 `tests/e2e/test_bridge.py` 中验证权限边界。以下用例复用相同页面、数据与权限清单，按表中的条件运行。正常用例的核心返回和页面收到的数据都要断言。

| 场景 | Brownfield | Isolation |
| --- | --- | --- |
| main 读 personal；settings 读同一记录；main 读 private | 分别允许、拒绝、拒绝 | 相同核心裁决 |
| 读取已授权，只撤销 observe | 读取成功，订阅拒绝，零事件 | 同左 |
| 核心允许，隔离策略额外禁止该请求 | 符合核心授权，执行一次 | 策略拒绝，零业务调用 |
| 策略允许，核心拒绝；或经策略规范化后的参数超出 scope | 对相应最终参数执行核心拒绝 | 核心对最终载荷拒绝，零业务调用 |
| 外部文档、普通子框架、另一窗口会话、关闭或重载时的迟到结果 | 无越权调用或交付 | 同左，并撤销旧密钥 |
| 无有效认证的业务消息、认证失败、重复信封、旧会话信封 | 按直接模式原有的会话与权限测试验收 | 全部在分派前拒绝；重复提交一份已成功消息时总业务调用仍为一次 |
| 开发和生产来源、隔离策略加载异常 | 仅配置的开发来源可用于 dev；发行配置只启用包内来源 | 同左；隔离策略独立加载，失效时桥关闭 |

- 在六格分别运行 `python -m pytest tests/e2e/test_bridge.py --ipc-mode=<mode> --desktop=<desktop>`。核对三种环境的实际后端及下行行为，尤其是 Linux 的 receive 持有、回复和撤销。
- 归档六格报告和差异表，独立标记拒绝发生的位置。策略前置拒绝时核心命令路由应无该请求；核心拒绝时应有拒绝记录；两者均须无业务副作用。

**验收（首个里程碑）**　六格必测项全部通过，同一授权在两种模式有相同的权限上限；Isolation 可进一步收窄。切换模式只变更框架配置和隔离资源，应用调用和能力文件一致。任何一格跳过、意外降级、误投递或拒绝后仍执行，均不能计入通过。

## 阶段 4 · 完整运行时、应用 SDK 和诊断

- 实现 App、窗口代理、后台 asyncio 循环、有界线程池和资源表。覆盖长任务期间窗口可操作、跨会话句柄拒绝、翻页与显式关闭、窗口退出回收。
- 在 `tests/contracts/test_lifecycle.py` 覆盖取消与完成竞态、慢订阅者、过载和关闭。每个已接受命令最多一个终态，终态容量有预留，迟到结果被丢弃。
- 补齐配置校验、能力组合、参数模式、应用模板、dev 和 doctor。校验未知权限、权限组循环、scope 类型错误；诊断输出解释器来源、有效授权、IPC 模式和运行后端。

**验收**　`python -m pytest tests/contracts -q` 通过。三组桌面运行 `tests/e2e/test_runtime.py` 验证 UI 响应、窗口回收和用户数据隔离；运行时改动重新通过阶段 3 六格。

## 阶段 5 · 插件与工作进程

- **插件。** 实现 `prepare_plugins(config, app, platform=...)`，在 `examples/plugins/notes/` 将既有示例迁移为独立 wheel。只加载启用的入口，按依赖排序，校验描述文件和版本。测试 setup 中途失败、未启用插件的导入计数、循环依赖及逆序清理。
- **worker。** 实现 `src/serpens/worker.py`，使用项目解释器启动模块级入口，经私有管道交换长度分帧的 JSON。测试正常任务、半帧 EOF、worker 异常退出和下个请求创建新 worker。原窗口收到一次确定的失败，其他窗口可继续使用。
- 将同一个已授权命令分别配置为进程内和 worker 执行，确认拒绝发生在任务派发前。诊断记录关联页面请求 ID 和内部任务 ID。

**验收**　`python -m pytest tests/contracts/test_plugins.py tests/contracts/test_worker.py` 通过；六格运行 `tests/e2e/test_extensions.py`。notes 插件通过相同 SDK 产生与阶段 3 一致的权限结果，禁用后不可调用。worker 失败后新任务成功，退出应用后测试创建的进程与管道均已回收。

## 阶段 6 · 从实测虚拟环境构建并发布验收

- 实现 build 捕获实际 .venv、基础 CPython、原生扩展、包资源与插件元数据；在暂存目录组装可搬移运行时。doctor 标出未收集的外部来源。核对开发环境与发行清单。
- 在对应平台分别生成 Brownfield 和 Isolation 发行物，记录哈希、系统依赖、有效权限和隔离资源。Windows 产出安装器，Ubuntu 产出 deb；Ubuntu 每种模式的同一份包分别安装到 Wayland 与 X11 验收环境。
- 在无法访问开发目录的干净系统中安装、断网启动，测试含空格和非 ASCII 字符的安装路径。运行动态导入、包数据、NumPy 原生计算、插件发现与子解释器进程启动；运行升级保留用户数据的用例。验收驱动位于安装包外，只测试安装后的入口。

**验收（发布候选）**　在六格以安装产物重新执行阶段 3 权限用例以及插件、worker 和离线冒烟用例。每格留下产物哈希、实际引擎与后端、私有解释器路径、用例结果及拒绝计数。Windows 与 Ubuntu 各自的构建可追溯到已调试环境；六份报告均通过，方可宣告架构文档中的首版平台和 IPC 承诺已验证。

## 重点复核

| 容易遗漏的条件 | 对应验收 |
| --- | --- |
| Wayland 会话中 GTK 实际走了 X11 | 阶段 0 检查实际后端，阶段 3、6 写入报告 |
| 核心拒绝与隔离策略拒绝都显示为页面失败 | 阶段 3 对照核心判定记录、处理函数计数和页面交付 |
| 导航后原窗口标签被新会话复用 | 阶段 1、2、3 验证迟到消息、旧订阅和旧密钥失效 |
| 插件初始化失败或 worker 半帧退出留下部分状态 | 阶段 5 验证回滚及后续调用 |
| 开发机路径或系统 Python 掩盖发行物缺件 | 阶段 6 在独立干净系统运行同一安装产物 |
