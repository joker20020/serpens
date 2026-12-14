# Serpens 桌面 GUI 框架架构设计

0.4.0 开发版按[框架源码结构与验收记录](desktop-acceptance.md)划分宿主、消息、插件、工具链及分发模块。平台能力以[桌面功能对照](tauri-parity.md)为准。

首版设计基线 · 2026-12-12

本文面向框架实现者、应用开发者和插件作者。第 1–3 节定义宿主和平台边界，第 4–6 节描述调用、执行与交付，第 7–10 节定义公共概念、安全策略、插件协议和高级机制，第 11 节给出发布条件。文中的示例用于说明设计目标。当前可用的字段、调用方式及平台差异见 [应用开发](development.md)、[IPC 与权限](ipc-security.md) 和 [插件开发](plugins.md)。

Serpens 从本地 HTML 和 JavaScript 加载前端。Vue 和 React 项目由 npm CLI 构建静态资源并启动桌面宿主。独立 TypeScript 包 `@serpens-app/api` 在调用时连接宿主注入的桌面桥，命令、事件和目录查询复用当前窗口的 IPC 会话与能力检查。开发服务器热更新、自选基础解释器和额外动态库配置属于设计方向。应用作者可通过发行平台的原生包验证结果核对兼容性。

## 1. 目标与已确认的决策

Serpens 让开发者用 Web 技术编写界面，用 Python 编写后端，并把应用交付给没有预装 Python 的用户。首版承诺支持 Windows 11 x64 和 Ubuntu 24.04 x86_64。Ubuntu 上的 Wayland 和 X11 均为正式验收目标。框架自行实现窗口宿主、平台适配、通信协议和生命周期。Windows 接入 WebView2，Linux 接入 WebKitGTK。框架后端全部用 Python 编写，可以使用底层原生库及其通用绑定。Vue、React 和静态 HTML 模板共用 JavaScript IPC 桥。

运行、调试和打包都使用 `src-serpens/.venv`，开发者在其中验证的解释器与已安装依赖构成发行输入。最终应用自带完整 CPython 环境。窗口宿主和业务代码默认共用一个 Python 核心进程，按需启动 Python 工作进程。

### 路线选择

| 讨论过的路线 | 取舍与决定 |
| --- | --- |
| 框架直接接入系统 WebView | 已选。Serpens 掌握窗口、导航和消息行为，需要分别测试各桌面适配器。 |
| WebView 到核心的 IPC | 首版支持 Brownfield 和 Isolation，模板默认 Brownfield。开发者按应用切换，业务命令、插件 API 和能力文件在两种模式间共用。 |
| 通过 pywebview 接入同一组引擎 | 可减少宿主开发量，用户已明确要求由框架自行实现这一层。 |
| 随包分发 Qt WebEngine | 可统一引擎版本，会增加安装包内容和引擎维护责任。用户选择系统 WebView。 |
| 每个应用固定启动独立业务进程 | 原生扩展故障隔离更好，但普通命令也要序列化，且多启动一个解释器。用户选择按需隔离。 |

## 2. 运行结构

```text
WebView 渲染页面             Python 核心进程                         可选进程
应用 HTML / CSS / JS        UI 主线程 ── 平台适配器、窗口、导航
      │                         │
Serpens JS SDK  ←─原生消息─→  来源校验、窗口会话、请求路由
                                │
                           后台 asyncio 循环 ── 异步命令
                                ├── 有界线程池 ── 同步命令
                                └── 工作进程管理器 ←─管道─→ 私有 CPython
```

系统引擎管理实际的渲染和辅助进程数量。应用面向逻辑窗口编程。每个窗口有稳定的窗口 ID，每次加载应用文档获得新的会话，防止导航前后的请求混用。

| 模块 | 拥有的状态与职责 |
| --- | --- |
| 平台适配器 | 原生窗口和 WebView 句柄、UI 消息循环、导航与消息订阅、页面资源加载、线程投递、资源释放。 |
| 核心运行时 | App 生命周期、窗口注册表、命令注册表、权限表、会话、进行中的请求、任务上限及关闭流程。 |
| Python 应用 SDK | 提供 App、窗口代理、命令声明、事件和取消上下文。窗口代理的操作由运行时投递到 UI 线程。 |
| JS SDK | 提供 invoke、listen 和取消接口。处理握手、请求关联、超时、错误及取消订阅，隐藏平台差异。 |
| 构建工具 | 解析项目清单，生成前端产物，准备私有解释器和依赖，检查动态库，生成安装包及依赖清单。 |

## 3. 桌面原生宿主

两端从 `ProjectConfig` 读取窗口、虚拟主机、运行时和构建设置。应用、SDK 和隔离帧各用独立来源，适配器用同一组来源解析本地资源、约束导航和验证 IPC。完整字段与平台差异见[项目配置](configuration.md)。

**Windows。** 在 UI 主线程初始化 COM STA，创建 Win32 顶层窗口并运行消息循环。通过官方 WebView2 Loader 异步创建 environment、controller 和 WebView。窗口尺寸、焦点和 DPI 变化交给 controller。用原生 web message 接口收发消息，关闭时注销回调并按逆序释放对象。建议用 ctypes 调用 Win32，用 Python 声明所需的最小 COM 接口或借助通用 COM 绑定。原型必须验证回调引用寿命、引用计数以及创建途中关闭窗口的情况。[WebView2 线程模型](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/threading-model) · [WebView2 消息接口](https://learn.microsoft.com/en-us/microsoft-edge/webview2/how-to/communicate-btwn-web-native)

**Linux。** 通过与私有解释器 ABI 匹配的 PyGObject 访问 GTK 4 和 WebKitGTK 6.0 API。由 GTK 主循环管理窗口，把 WebView 装入窗口，用 UserContentManager 注册消息处理器。完成结果通过主循环投递给相应窗口。打包时一并验证 GI 类型描述文件、共享库、WebKit 辅助进程和图形会话。[PyGObject 接口](https://pygobject.gnome.org/guide/api/api.html)

**macOS 实验宿主。** 开发版通过 PyObjC 接入 AppKit 与 WKWebView，复用 [WebKit 资源校验、文档握手和消息队列](../src/serpens/host/webkit.py)。主机使用独立脚本世界，桌面开发入口使用临时网站数据存储。现阶段未交付 macOS 应用包、签名及公证。平台验收见 [macOS 工作流](../.github/workflows/macos-acceptance.yml)。

**窗口与托盘。** 自定义菜单是独立的隐藏窗口。原生托盘只向配置中指定的窗口发起显示操作，前端恢复主窗口和退出还要经过单独的动作授权。见[交互与配置](windows-and-tray.md)和[逐项能力核对](tauri-parity.md)。

**共同接口。** 每个适配器实现启动、建窗、投递 UI 操作、装载应用资源、收发消息、拦截导航和关闭。生产资源在 Windows 使用虚拟主机映射，在 Linux 使用已注册的应用 URI scheme。适配器提供当前窗口和已提交文档的可信标识。桥接仅对本地应用的顶层文档开放，外链交给系统浏览器。首个原型需在两个引擎验证来源和主框架限制，并验证 ES 模块、资源 MIME、相对路径和样式加载。

启用命令桥的窗口限定为应用自有页面。Brownfield 禁止嵌入子框架和对象。Isolation 只允许宿主为当前文档创建的专用隔离帧；顶层页面负责转发该帧封装的消息，隔离帧没有窗口能力或独立的命令入口。适配器在导航开始时撤销旧会话，只在可信文档提交后重新握手。开发模式同样限制为清单指定的本机来源。无法确认文档归属时，宿主拒绝分发命令。

## 4. 通信模式、消息协议与执行线程

### 4.1 进程拓扑与底层 IPC

首版的进程拓扑以 **Python 核心进程为中心**。它托管原生窗口、权限路由、应用后端和默认插件实例。系统 WebView 管理网页内容进程及其内部辅助进程。应用启用进程执行任务时，核心才启动额外的 CPython worker。图中左侧表示逻辑通信端点，实际的渲染进程分配由引擎决定。

```text
WebView 页面 A ─┐
                ├─ 引擎管理的原生 IPC ─ Python 核心进程 ─ 私有管道 ─ 可选 worker
WebView 页面 B ─┘                      │
                                      └─ 进程内函数调用 ─ 默认业务和插件
```

**渲染进程 ↔ 核心进程。** 核心创建 WebView 并注册原生消息回调，引擎负责跨越浏览器与内容进程边界。上图表示物理端点。两种模式共用这条原生 IPC；Isolation 在 WebView 内增加一个隔离文档，具体的渲染进程分配由引擎决定。模式选择只影响页面与核心这段路径，后续插件调用和 worker 管道遵循同一契约。

#### 两种模式如何切换

默认模板省略模式配置，等价于 `security.ipc.mode = "brownfield"`。应用作者可以在 serpens.toml 加入以下配置启用 Isolation。字段名是 Serpens 的设计。构建时校验 mode、隔离资源和策略入口，记录到有效配置。模式按整个应用生效。开发时修改配置需重启宿主，发行时需重新构建；JS 页面和插件没有运行期切换入口。

```toml
[security.ipc]
mode = "isolation"
isolation_dir = "frame"
```

隔离目录独立于主前端产物，包含受信入口 `index.html` 和应用作者审阅的策略模块。dev 和发行应用都从本地资源加载隔离帧。Vite 的主页面构建产物进入 `isolation/`，隔离策略仍从 `frame/` 加载。构建器将帧的入口与脚本打成自包含资源并记录哈希。无效模式、资源缺失或策略加载失败时报告错误，保持业务桥关闭。只有显式选回 Brownfield 后才能使用直接路径。[Tauri Brownfield 配置](https://v2.tauri.app/concept/inter-process-communication/brownfield/) · [Tauri Isolation 的配置与平台限制](https://v2.tauri.app/concept/inter-process-communication/isolation/)

#### Brownfield 与 Isolation 的消息时序

| 阶段 | Brownfield（默认） | Isolation（显式启用） |
| --- | --- | --- |
| 建立会话 | 宿主核对顶层应用文档，SDK 完成协议握手，建立窗口会话。 | 在同样的来源检查后，宿主创建独立来源的沙箱帧，建立绑定当前窗口与文档的认证通道。帧及策略就绪后开放业务消息。 |
| 页面上行 | SDK → 原生消息桥 → Python 核心。核心以窗口能力、scope 和参数模式判定请求。 | SDK → 隔离帧策略 → 认证封装 → 主页面转发 → 原生消息桥 → Python 核心。策略可检查、拒绝或规范化参数。核心验封后对最终载荷执行完整的同一套授权。 |
| 响应、事件下行 | 核心 → 原窗口会话 → SDK。命令按请求 ID 完成，事件按授权订阅投递。 | 首版沿用左列的定向下行。隔离策略只介入上行。已获准返回主页面的数据可被该页面脚本读取。Ubuntu 的 receive 为上行领取请求，须经隔离封装，回复绑定原调用的 Promise。 |
| 会话结束 | 导航、重载或关闭撤销会话及其订阅。 | 同时释放隔离帧、密钥、序号状态和待决接收。重新加载需建立新的认证通道。 |

Tauri 的 Isolation 在沙箱 iframe 中检查上行消息，使用运行时密钥和 AES-GCM 封装，经主页面转发到核心。Serpens 沿用该路径，并拟按文档会话生成独立密钥。宿主仅向它创建并能验证身份的隔离文档交付密钥，主页面只接触待检查的原始请求和封装后的信封。适配器必须验证私有引导路径在两个引擎上的可行性，禁止通过主页面可读的配置、URL、DOM 或消息向隔离帧传递明文密钥。[Tauri Isolation 的消息步骤](https://v2.tauri.app/concept/inter-process-communication/isolation/)

认证信封绑定协议版本、窗口实例、文档会话、方向和序号。每把密钥使用唯一的 AES-GCM nonce，核心维护会话内的防重放状态。隔离帧只接受来自所属顶层文档的输入；策略仅能修改业务参数，请求关联、会话和操作身份由框架固定。握手引导仅允许创建通道，无法调用业务。握手完成后，invoke、subscribe、unsubscribe、cancel 和 receive 等上行消息统一执行模式校验。Isolation 下，原生入口即使被页面直接调用，也只接收当前会话有效的认证信封。任何验封失败均在命令分派之前结束。

**核心进程 ↔ 工作进程。** 建议首版为每个 worker 建立两条单向匿名管道，分别用于下发任务和回传结果，组合成一条双向私有连接。核心在启动子进程时创建管道，Windows 只传递指定的可继承句柄，Ubuntu 只传递指定的文件描述符，双方立即关闭不用的端点。每帧由 4 字节无符号大端长度和对应字节数的 UTF-8 JSON 组成；接收端先检查长度上限，再读满正文。每个方向用单一写队列防止帧交错，读取与 UI 线程分开。worker 就绪后报告协议版本，核心随后才分配任务。EOF、半帧中断或子进程退出使该连接失效，核心按第 5 节处理在途任务。新 worker 使用新的管道。

**跨窗口与跨 worker。** 两个页面即使位于不同渲染进程，也通过核心交换应用状态。worker 只连接创建它的核心。页面启动隔离任务时，请求依次经过“原生桥 → 核心授权与调度 → worker 管道”；核心保存页面请求 ID 与内部任务 ID 的映射，将结果送回原会话。普通插件调用在 Python 进程内完成，不经过 worker 管道。

#### 各端点的接入方式

**首版采用异步消息传递。** 页面发起操作时，JS SDK 通过系统 WebView 的原生消息接口交给 Python 宿主。宿主根据来源、会话和权限决定是否执行。页面接收两类业务消息：与某次调用关联的结果，以及已订阅主题的通知。插件复用同一条路径，发布应用的业务 IPC 无需监听本机 TCP 端口。

| 通信双方 | 传输与方向 | 用途 |
| --- | --- | --- |
| Windows 页面 ↔ Python 宿主 | 页面用 WebView2 的 postMessage 发送，宿主接收 WebMessageReceived。宿主用 PostWebMessageAsJson 下发，SDK 监听 message。 | 命令、响应和定向事件共用一个逻辑协议。 |
| Ubuntu 页面 ↔ Python 宿主 | 页面通过 WebKitGTK 的 script message handler 上行。下行建议使用带回复的 handler：SDK 保持一个待决的 receive 请求，宿主有消息时回复该页面的 Promise，SDK 消费后再次接收。队列为空时异步等待。 | 待决接收绑定文档会话，导航时撤销。在 Wayland 和 X11 上使用同一套协议。 |
| Python 核心 ↔ Python 插件 | 默认在核心进程内调用已登记的 Python 处理函数，结果回到原请求。 | 插件调度继承页面调用的授权与取消上下文。 |
| Python 核心 ↔ worker | 核心通过私有双向管道发送有长度前缀的 UTF-8 JSON 帧，按任务 ID 关联进度、结果或失败。单独收集标准输出和错误日志。 | 仅对声明为进程执行的任务启用；核心将结果路由给原调用者。 |
| 开发服务器 → 页面 | HTTP 加载前端资源，开发工具可使用 WebSocket 通知热更新。 | 仅承担开发期的资源与刷新，dev 中的 Python 命令仍经原生桥执行。 |

Windows 和 Linux 的适配器向 SDK 提供相同的收发语义。[WebView2 消息接口](https://learn.microsoft.com/en-us/microsoft-edge/webview2/how-to/communicate-btwn-web-native) · [WebKitGTK 带回复的消息处理接口](https://sources.debian.org/data/main/w/webkit2gtk/2.44.2-1~deb11u1/Documentation/webkitgtk-6.0/method.UserContentManager.register_script_message_handler_with_reply.html)

### 4.2 按交互目的选择模式

| 模式 | 发起方与接收方 | SDK 语义 | 典型场景 |
| --- | --- | --- | --- |
| 请求／响应 | 页面 → 核心 → 原页面 | invoke 返回 Promise。每个已接受的请求最多产生一个终态，可以并发，按请求 ID 匹配。 | 读取笔记、保存设置、执行计算并取得结果。 |
| 发布／订阅 | 页面订阅，核心或插件 → 已授权的订阅者 | listen 等待宿主确认，返回异步取消订阅函数。事件无业务返回值，订阅者按窗口、会话、主题和范围筛选。 | 通知笔记变化、报告导出进度。 |
| 窗口间协作 | 窗口 A → 核心 → 窗口 B | A 调用授权命令修改共享状态。核心向有订阅权限的 B 发事件，B 可再读取状态快照。 | 编辑窗口保存后刷新列表窗口。 |
| 大结果分页 | 页面 → 核心，分次请求 | 核心返回绑定会话的资源句柄；后续命令按游标和大小读取片段，结束时释放。 | 分页结果集、大表格。连续二进制流和带背压的专用 channel 属于后续扩展。 |

例如，导出报表时，页面先等待进度订阅成功，再调用导出命令。核心可把进度定向发给该会话，最终文件句柄或错误通过原命令的 Promise 返回。即使中间进度因队列拥塞而合并，调用者仍可据命令结果判断是否成功。[Tauri 命令、事件与通道](https://v2.tauri.app/develop/calling-frontend/)

### 4.3 会话与消息示例

可信顶层文档提交后，SDK 发 hello，宿主验证原生来源、协商协议版本并返回 ready 和新的 session。SDK 此后在每个信封中带上该 session，核心与宿主记录交叉核对。版本不兼容时终止握手。请求 ID 由 SDK 在本会话内唯一生成，订阅 ID 由宿主分配。两者都只用于关联消息。

下面是主窗口读取笔记的一次完整业务往返。示例用 JSON 数组并列展示时序，每个元素单独作为一条消息传输。

```json
[
  {"v":1,"type":"invoke","session":"s1","id":"r1","command":"notes.read","args":{"collection":"personal","id":"42"}},
  {"v":1,"type":"result","session":"s1","id":"r1","value":{"title":"计划","body":"周五发布"}}
]
```

主窗口获授第 9 节的 notes:observe 权限后，可监听个人集合的笔记变化。订阅登记和首个确认按顺序进入会话输出队列，随后才能向该订阅发送事件。取消订阅确认后，SDK 丢弃已在途的该订阅事件。

```json
[
  {"v":1,"type":"subscribe","session":"s1","id":"r2","topic":"notes.changed","filter":{"collection":"personal"}},
  {"v":1,"type":"result","session":"s1","id":"r2","value":{"subscription":"sub1"}},
  {"v":1,"type":"event","session":"s1","subscription":"sub1","topic":"notes.changed","payload":{"collection":"personal"}},
  {"v":1,"type":"unsubscribe","session":"s1","id":"r3","subscription":"sub1"},
  {"v":1,"type":"result","session":"s1","id":"r3","value":null}
]
```

**交付与故障契约。** 失败以同一请求 ID 的 error 信封返回，包含稳定错误码和可显示信息。SDK 超时或收到 AbortSignal 时向宿主发送带原请求 ID 的 cancel；宿主只取消该会话自己的任务。首个终态生效，迟到消息丢弃。导航、窗口关闭或渲染进程退出时，宿主撤销旧会话，清理等待、订阅和输出队列。重新握手后由应用重新订阅和查询快照。桥接层不会自动重试写操作；需要重试的业务应以业务幂等键处理执行结果不明的情形。

**流控。** 核心限制帧大小、每会话在途命令、订阅数和待发队列。接受命令时为终态预留容量；过载时在执行前返回 BUSY。进度通知可按任务合并，状态变更通知丢失后由快照恢复。超出大小限制的响应以错误终结，SDK 可改用分页入口。各平台原型需用同一组协议用例验证并发乱序返回、取消竞态、慢订阅者、重载和 worker 退出。

### 4.4 命令如何在线程间执行

下面是拟定的公开接口。一个按钮点击即可完成一次完整的跨语言调用。

```python
app = App()

@app.command("report.summary")
def report_summary(rows: list[float]) -> dict:
    return {"count": len(rows), "total": sum(rows)}
```

```typescript
const summary = await invoke("report.summary", { rows: [10, 20] })
```

1. 宿主在可信主文档就绪后与 SDK 完成协议版本握手。每个请求携带请求 ID、命令名和 JSON 参数。
2. 在原生回调中记录窗口与当前会话，检查消息大小、版本、命令登记和窗口授权，再校验参数并排队执行。页面提交的窗口 ID 不参与授权。首版参数限于 JSON 可表示的值，按声明校验字段、类型和数值范围。
3. UI 回调及时返回。异步命令在后台事件循环执行，同步命令进入有界线程池。应用共享的可变状态应由应用显式同步。调用窗口 API 时异步切回 UI 线程，禁止在 UI 线程同步等待命令。
4. 结果携带同一请求 ID，由 UI 线程发给原窗口会话。错误提供稳定的错误码和可显示信息，详细异常记录在本地日志。每个请求最多完成一次。
5. 事件独立于请求，支持指定窗口和取消订阅。页面重载、关闭、超时或取消时释放订阅和等待项，丢弃迟到结果。已运行的同步函数协作取消，取消不承诺撤销已经发生的业务操作。

命令表在启动时根据声明生成，窗口按清单获得可用命令集合。UI 专用命令也经同一路由校验。页面消息只传数据，协议排除任意 Python 表达式、模块名动态调用和 pickle。默认限制单条消息大小和每窗口在途数。批量数据留在后端，由应用返回摘要或分页结果。

## 5. 工作进程与故障恢复

开发者将可导入的命令显式标记为进程执行。核心进程用安装包内的解释器启动专用 worker 模块，按声明加载处理函数。双方以专用管道交换有长度边界的结构化消息，业务日志有独立输出通道。工作进程只接收其命令所需的数据，不持有窗口句柄。此处提供的是故障隔离，工作进程仍以当前用户权限运行。

工作进程异常退出时，核心将其未完成请求标为失败并回收资源。下次调用可启动新进程，有副作用的任务由业务方决定是否重试。阻塞严重或需要硬取消的任务可独占工作进程。普通同进程命令若触发原生扩展崩溃，会结束整个应用。需要隔离的库应在工作进程内延迟导入。

启动顺序为读取清单、加载应用注册项、启动后台调度器、创建窗口、装载文档、完成握手。默认关闭最后一个窗口后停止接收命令，取消排队任务，限时等待工作进程再终止，释放 UI 资源并退出。开发文档需明确，同进程的同步命令必须能自行结束或响应取消；线程不能安全地强制终止。

## 6. 开发、构建与分发

项目以 `src-serpens/pyproject.toml` 声明 Python 依赖，在 `serpens.toml` 中指定应用 ID、入口、窗口和命令授权。Python wheel 的发行名是 `serpens-desktop`，提供 `serpens init`、`dev`、`build` 和 `doctor`。npm 脚手架调用 wheel 中的模板生成器，npm CLI 使用开发者同步后的项目解释器执行同一套后端命令。Vite 的静态输出在构建后按 IPC 模式进入各自的本地资源目录。[安装与开发入口](development.md)

**模板中的日常用法。** 开发者在 `src-serpens/` 显式执行 `uv sync`，同步 `.venv` 并生成锁文件。Ubuntu 的桌面环境使用系统 CPython 和系统 GI 绑定，首次同步前用 `uv venv --python /usr/bin/python3 --system-site-packages` 创建。npm CLI 构建前端后使用项目解释器启动 Serpens。静态 HTML 模板可直接在 `src-serpens/` 运行 Python 命令。调试和构建沿用同一解释器和锁文件。

1. **捕获实测环境。** build 调用该解释器读取版本、ABI、CPU、基础安装位置和实际安装目录。以环境中的包文件、原生扩展、分发元数据和包数据为输入，包括手工安装的包和开发工具。版本清单和内容哈希作为构建输出，用于核对和定位差异。默认路径不联网重新解析、升级或替换 Python 包。副本在暂存目录中组装，开发环境保持可继续调试。
2. **转换为可搬移的私有运行时。** 标准 venv 引用基础 CPython，启动脚本也可能记录开发机绝对路径。构建器收集该基础安装的解释器、标准库及其扩展，合入虚拟环境实际安装的文件，生成指向交付环境的入口，并核对原生库依赖。对 editable 安装、指向项目外的 .pth 或符号链接、系统 site-packages 及无法搬移的基础安装，doctor 列出具体来源和处理方式。项目自身的源码按项目入口随包交付；其他外部来源需显式纳入或转换为可分发的包。遇到无法收集的依赖，构建报出具体缺项。[Python 虚拟环境的路径与可移植性](https://docs.python.org/3/library/venv.html#how-venvs-work)
3. **组装目录。** 运行时、应用 wheel、静态资源和发行清单随包安装；设置、缓存和日志进入用户数据目录。Windows 快捷方式直接指向包内 pythonw.exe 并传入隔离启动参数及模块入口，Linux 桌面入口以绝对路径启动私有解释器。启动时忽略用户 site 和外部 PYTHONPATH，工作进程复用同一解释器。
4. **交付系统依赖。** 在 Windows 11 x64 和 Ubuntu 24.04 x86_64 分别验收对应产物。Windows 安装包随附 x64 WebView2 Loader，缺少 Evergreen Runtime 时自动联网安装。离线机器可预装微软的独立安装包。Ubuntu deb 声明发行版对应的 GTK、WebKitGTK 和 GI 运行依赖，完全离线安装还需备齐同一发行版的系统包。基础交付目标为完成安装后断网运行。[WebView2 分发](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution)
5. **做可重定位验证。** 比对开发环境与暂存环境的 CPython 版本、ABI、包清单和原生扩展文件。把成品安装到包含非 ASCII 字符和空格的新路径，在无法访问项目 .venv 和基础 Python 的干净系统上，运行同一组业务冒烟测试。检查原生扩展依赖的动态库解析位置，并随包保留第三方许可证和组件清单。升级按完整应用版本替换运行时与依赖；用户数据独立保留。

**高级配置。** 开发者可显式指定其他虚拟环境路径、可重定位的基础 CPython、额外动态库和外部工具。自定义环境仍可走同一套运行、调试和成品验证流程。Windows 与 Linux 各自在对应平台准备并验证虚拟环境。Linux 的系统库兼容范围、CPU 架构和 WebView 版本由目标平台验收矩阵单独记录。

## 7. 核心概念与项目结构

| 概念 | 谁创建、谁持有 | 开发者可以依赖的行为 |
| --- | --- | --- |
| App / AppHandle | 每次启动一个 App，核心向后台任务提供代理 | App 持有注册表和全局状态。AppHandle 负责向所属线程投递操作，退出后调用返回关闭错误。 |
| Window / WebView | 宿主管理顶层窗口和渲染页面，首版每窗口一个 WebView | 配置中的窗口标签用来授予权限，运行实例和文档会话各有自己的 ID。复用标签或重载页面会创建新会话。 |
| Command / Event | 应用或插件声明，核心统一路由 | 命令有结果或错误，事件用于单向通知。订阅按主题及会话授权，默认只向指定窗口发送。 |
| State / Resource | 应用或插件在核心中创建 | 状态随其所有者存活。文件、游标等资源留在 Python，页面只拿到绑定到当前会话的不透明句柄。 |
| Permission / Scope | 核心、应用或插件声明可授权的操作及参数规则 | Permission 标识能做的操作，Scope 限定操作对象，例如对话框可选的文件类型或可读的逻辑集合。 |
| Capability | 应用作者编写，构建器校验，核心执行 | 将一组权限及其作用域绑定到指定平台、窗口标签和文档来源。安装插件与授予页面权限是两个步骤。 |
| Plugin | 应用作者显式启用的 Python 发行包 | 通过公共 SDK 注册命令、事件、状态和生命周期钩子。可附前端绑定，底层仍走同一协议。 |

推荐将 Web 前端源码放在仓库根目录的 `src/`，在 `src-serpens/` 集中管理 Python 入口、uv 环境、窗口配置与权限。两种模式的前端产物、共享 SDK 和独立隔离策略在 Serpens 项目目录下分别使用 `brownfield/`、`isolation/`、`sdk/` 和 `frame/`。适配层维护 UI 线程对象、操作系统句柄和内部 IPC 编码。应用和插件通过公共接口接入。[推荐项目结构](development.md#推荐项目结构)

Tauri 把核心、WebView 和异步消息作为基础，并以共享状态供多个命令使用。Serpens 将这套关系映射到 CPython 的对象生命周期和线程调度。[Tauri 进程模型](https://v2.tauri.app/concept/process-model/) · [进程间通信](https://v2.tauri.app/concept/inter-process-communication/) · [状态管理](https://v2.tauri.app/develop/state-management/)

## 8. 安全模型与权限执行

### 8.1 信任边界

| 边界 | 信任假设与责任 |
| --- | --- |
| 主页面 → 隔离帧（Isolation） | 主页面及其依赖可发起请求。隔离帧及策略属于单独审阅的受信代码，可进一步缩小请求范围。Python 核心独占窗口能力的最终裁决权。最终可执行的操作须同时通过隔离策略、核心授权和资源级检查。Brownfield 直接从核心授权开始。 |
| 页面 → 核心 | 页面、JS 依赖与输入数据均可能提交无效或越权请求。核心以宿主观测到的窗口、顶层来源和文档会话识别调用者，并逐次授权。受信页面内的任意脚本都可能使用该页面已经获授的能力。 |
| 核心 → 插件 | 加载的 Python 插件和其原生扩展属于受信应用代码，具有当前进程的系统权限。应用作者负责选择发行来源和版本。窗口权限约束页面经桥接可触发的操作。 |
| 核心 → 工作进程 | 结构化消息与单独的进程寿命提供故障隔离。若将来要执行不受信第三方代码，需要单独设计操作系统沙箱。 |
| 构建机 → 安装包 | 构建记录实际环境、文件哈希、授权和插件版本。校验发布者身份依赖分发渠道或安装包签名，随包哈希用于追踪内容变化。签名凭据由发布者在构建产物之外管理。 |

### 8.2 声明、授予与合并

应用命令、核心命令、插件命令和可订阅事件均有命名空间。以只读笔记插件为例，插件声明权限 `notes:read`，对应命令 `notes.read`，其 scope 类型为“可读集合 ID”。应用作者可以选择只把个人集合授予主窗口。以下为一份完整的能力文件。

```toml
id = "main-notes"
windows = ["main"]
platforms = ["windows", "linux"]
origin = "app"

[[grants]]
permission = "notes:read"
allow = ["personal"]
deny = ["private"]
```

构建器只编译应用列出的能力文件。它校验每个窗口标签、插件 ID、权限名、scope 类型和平台适用性。未知标识、重复声明、类型不匹配或缺少必需 scope 会给出指向文件及字段的错误。命令注册本身不产生授权。窗口、平台、来源必须同时命中一条能力记录。对同一操作，匹配授权的 allow 取并集，匹配的显式 deny 优先；带作用域的资源必须命中 allow 并通过 deny 检查。空授权集合默认拒绝。权限组在构建时展开为具体操作，构建报告按窗口列出最终有效权限。

### 8.3 一次实际调用

主窗口执行 `invoke("notes.read", {collection: "personal", id: "42"})`。宿主验证来源及会话，核心找到命令与对应权限，校验参数模式，再调用插件声明的 scope 检查器。检查通过后，插件从经授权的集合中按 ID 获取记录。若记录属于其他集合，即使知道 ID 也不能读取。设置窗口发出相同请求会因缺少授权被拒绝；主窗口请求 `private` 同样被拒绝。拒绝发生在调用处理函数之前。核心校验调用资格，插件负责将实际读取的对象与已批准对象绑定。

文件系统类插件需要在实际打开资源时校验解析后的目标、符号链接或平台重解析点，并维持检查与使用之间的对象身份。普通字符串前缀比较不足以承担这项职责。插件如果无法在目标平台实现所声明的范围，就应在该平台禁用相应操作。事件主题也可携带敏感数据，发布时核对接收窗口和会话，订阅权限采用同样的命名与编译规则。

### 8.4 Web 内容与审计

配置中的 `origin = "app"` 是宿主计算的逻辑来源。开发与生产均将本地资源的已提交顶层文档映射到 app，共用一份窗口能力文件。开发服务器接入的设计要求是显式匹配协议、主机和端口，并对重定向目标重新校验。

生产静态资源采用清单索引，从逻辑 URL 映射到已构建文件。发行 CSP 仅允许声明的本地脚本和样式，限制连接目的地，禁用对象嵌入。Brownfield 禁用子框架。Isolation 的顶层 CSP 只放行专用隔离来源，并由宿主验证具体帧实例和生命周期；隔离文档使用独立 CSP，仅加载构建清单内的策略，禁止外部网络、嵌套帧和顶层导航。策略异常、认证通道失效或无法确认帧身份时停止处理请求。适配器必须验证策略实际生效，并拦截顶层导航、新窗口、下载和设备权限请求。开发模式可以为主前端的本机服务器及热更新连接单独授权。生产打包时排除开发来源与调试开关。授权拒绝和插件故障记录请求 ID、窗口标签、操作名与错误码，默认省略业务载荷和凭据。

Tauri 的 Runtime Authority 为窗口调用匹配能力，将作用域交给命令执行。上述合并规则、事件权限以及首版仅向本地顶层页面开放桥接，均为 Serpens 的具体设计。[运行时权限](https://v2.tauri.org.cn/security/runtime-authority/) · [能力](https://v2.tauri.app/security/capabilities/) · [命令作用域](https://v2.tauri.app/security/scope/) · [内容安全策略](https://v2.tauri.app/security/csp/)

## 9. 插件架构与开发契约

**插件是首版扩展机制。** 插件作者交付可安装的 Python 发行包。包包含静态描述文件、Python 实现以及可选的前端绑定。桌面集成功能如对话框和通知可通过相同契约开发。核心负责窗口、桥接、权限、调度和资源回收。平台窗口宿主提供可选的最小化到托盘。插件机制随首版交付，各项具体桌面插件可独立发布。

### 9.1 包结构与发现

插件 wheel 通过标准 entry point 公布入口。例如在插件项目的 pyproject.toml 中声明：

```toml
[project.entry-points."serpens.plugins"]
notes = "serpens_notes.plugin:create_plugin"
```

约定描述文件位于入口模块所属顶层包的 `serpens-plugin.toml`，作为 wheel 包数据交付。构建器从已安装发行包的元数据和文件记录读取，无需执行插件来发现能力。描述文件至少声明 ID、插件 API 主版本、支持平台、命令与事件的输入输出模式、权限映射、scope 类型，以及需要先初始化的其他插件 ID。发行版本取自 Python 包元数据。应用包使用下面的配置显式选择实现：

```toml
# serpens.toml 摘录
[plugins.notes]
distribution = "serpens-notes"
enabled = true

[security]
capabilities = "capabilities.toml"
```

插件安装在项目 .venv 后还需经应用启用。构建校验声明的发行包、入口 ID 和描述文件属于同一分发。已安装但未启用的插件不会因枚举入口而执行。项目仍按第 6 节捕获实际环境。插件的 Python 依赖由开发者在该环境安装和调试；可选 JS 包由应用前端构建并随静态资源交付。[Python 入口点规范](https://packaging.python.org/en/latest/specifications/entry-points/) · [Tauri 插件开发](https://v2.tauri.app/develop/plugins/)

### 9.2 注册、运行与关闭

下面给出与第 8 节能力文件配套的插件描述。核心内置的 exact-set 检查器从已校验的参数中取出 collection，按字符串精确匹配。这个只读插件没有需要先初始化的插件。

```toml
# serpens_notes/serpens-plugin.toml
id = "notes"
plugin_api = 1
command_api = 1
platforms = ["windows", "linux"]
requires_plugins = []

[commands."notes.read"]
input = { type = "object", properties = { collection = { type = "string" }, id = { type = "string" } }, required = ["collection", "id"], additionalProperties = false }
output = { type = "object", properties = { title = { type = "string" }, body = { type = "string" } }, required = ["title", "body"], additionalProperties = false }

[permissions."notes:read"]
commands = ["notes.read"]
scope = { kind = "exact-set", argument = "collection" }

[events."notes.changed"]
payload = { type = "object", properties = { collection = { type = "string" } }, required = ["collection"], additionalProperties = false }

[permissions."notes:observe"]
events = ["notes.changed"]
scope = { kind = "exact-set", argument = "collection" }

[permission_sets."notes:reader"]
permissions = ["notes:read", "notes:observe"]
```

第 8 节的能力文件仅授予读取笔记。若主窗口也要接收更新，可将其 grant 中的 permission 改为 notes:reader。构建器递归展开权限组，拒绝循环引用，要求组内各项能应用声明的 scope。订阅时核对调用者是否能观察请求的集合，投递时再将事件载荷中的 collection 与该订阅的有效范围匹配。读取权限不会自动授予订阅权。

| 时点 | 宿主和插件各做什么 | 失败语义 |
| --- | --- | --- |
| 构建 / dev 启动 | 验证插件和宿主 API 主版本、平台、依赖图、模式与能力引用。按依赖拓扑排序，同级按 ID 排序。 | ID 或命令冲突、缺失依赖、依赖环和不兼容版本均报告具体冲突。 |
| setup | 核心只导入已启用的入口，调用工厂创建实例，按顺序执行 setup(ctx)。插件注册描述文件中的处理函数与检查器，通过上下文申请状态、资源和清理回调。 | 注册采用暂存表；所有必需插件通过后统一发布。失败时回收当前插件已登记的资源，并逆序清理已初始化的实例。 |
| 窗口 / 会话 | 可选钩子接收 window_created、document_ready、window_closed 等通知。导航先执行宿主策略，插件可进一步拒绝。 | 回调异常记录插件 ID 与阶段；任何策略钩子失败都拒绝该操作。耗时工作交给后台执行。 |
| 命令执行 | 上下文提供当前窗口代理、只读的有效 scope、插件私有状态、日志和取消信号。命令可使用核心的线程或工作进程调度。 | 异常转换为稳定错误码；进程退出通过任务失败反馈给调用者。 |
| shutdown | 核心停止接收请求，撤销订阅，按初始化逆序调用清理回调，释放窗口、资源和 worker。 | 单个清理失败仍继续清理其余插件。插件清理函数应能安全地重复调用。 |

### 9.3 从插件作者到页面

插件的进程执行命令在描述文件的对应命令项下声明 `executor = "process"` 及模块级入口 `worker_entry = "package.module:function"`。构建器核对入口来自已启用的发行包。核心完成授权后传入经校验的参数及任务所需的最小 scope，worker 在实际访问资源时执行对象级检查。worker 自建数据库连接，不接收宿主实例、窗口句柄或插件状态对象。返回结果时核心再次核对请求会话。下例的 notes.read 采用默认的进程内执行。

以下为 notes 插件的入口示意。注册时，核心要求命令名、处理函数及其作用域检查器与静态描述一致。示例中的仓储由插件持有，按集合和笔记 ID 联合查询。

```python
class NotesPlugin:
    def setup(self, ctx):
        store = ctx.state["store"] = open_notes_store()
        ctx.on_close(store.close)
        ctx.commands.bind("notes.read", self.read, scope_key="collection")

    def read(self, call, collection: str, id: str) -> dict:
        return call.state["store"].get_note(collection=collection, note_id=id)

def create_plugin():
    return NotesPlugin()
```

这里的 `scope_key` 选择核心内置的精确集合 ID 检查器。路径、网络目的地等复杂 scope 应声明专用检查器。开启 `notes:read` 后，前端可直接使用通用 invoke，也可导入可选的类型化 `readNote()` 包装。包装函数只调用同一个命令。插件主版本、命令协议主版本、发行版本分别记录。发布不兼容的参数、事件或权限含义须提升对应契约主版本并在构建报告显示授权变化。插件随应用升级，终端用户无需配置 Python 包管理器。

## 10. 高级运行机制与运维

**消息与错误契约。** 握手协商协议主版本；主版本不匹配时停止桥接并给出版本诊断。请求按会话关联，核心保留在途表。响应区分成功数据与结构化错误，基本错误码为 INVALID_ARGUMENT、PERMISSION_DENIED、BUSY、CANCELLED、WORKER_EXITED 和 INTERNAL。客户端超时后撤销等待项，宿主按第 4 节协作取消。事件采用尽力投递，无持久重放或跨线程全局顺序承诺；依赖准确最终状态的页面在重连时通过命令读取快照。连续进度事件可按任务合并，一次性命令结果单独交付。

**多窗口与资源寿命。** 全局状态由 App 管理，插件状态按 ID 隔离命名，页面会话只拥有句柄和订阅。后端对句柄记录所有者、资源类型、允许操作及关闭回调。跨窗口传来的句柄在查询时拒绝；显式 close、窗口销毁、插件初始化失败或应用退出都会清理对应资源。需要跨窗口共享一份数据时，由后端向各窗口签发独立视图。创建新窗口须使用应用预先声明的窗口策略，默认拒绝由页面自行选择权限更高的标签。

**外部程序与二进制数据。** Python worker 使用应用随包解释器。需要独立可执行文件时，由具体插件在构建清单中申明目标平台、产物和哈希，绑定到具名操作，执行时传参数数组。生命周期由插件接入宿主的关闭流程。大文件或数据集保留在后端，首版通过分页或会话资源句柄访问；后续流式通道需要显式流 ID、背压、取消和缓冲上限。[Tauri 外部程序](https://v2.tauri.app/develop/sidecar/)

**开发诊断与升级。** doctor 输出解释器来源、插件图、协议版本、窗口有效权限及实际 WebView/GTK 后端。开发日志通过同一请求 ID 串起前端、核心和工作进程。发布测试应对比前一发行版的权限清单，列明新增操作与放宽的 scope。升级测试保留用户配置和数据，验证新插件版本与旧数据协同工作；有持久数据的插件自行声明数据版本、迁移事务与恢复方式。

## 11. 首版范围与验收

首版包含窗口管理、静态资源、命令与事件、能力编译和执行、按需工作进程、插件 SDK 与装载器、开发模式、诊断工具和双平台发行流程。以一个可单独安装的 notes 示例插件验收公共契约。菜单、通知、自动更新和流式传输可在首版基础上扩展。

| 阶段 | 可交付结果 | 通过条件 |
| --- | --- | --- |
| 原生宿主验证 | 两端各一个 Python 原生窗口 | 加载本地 ES 模块；页面发消息并收到回复；重载、调整尺寸和连续关闭正常；外部导航和子框架不能调用特权命令。 |
| 共享核心 | 同一示例应用同时运行于两端 | 两个窗口分别发起同名请求；异步与同步命令能返回；错误、取消、过载和窗口关闭均有确定结果；持续任务期间窗口可操作。 |
| 安全权限 | 编译后的窗口授权表与宿主判定记录 | 测试默认拒绝、允许集合、显式拒绝优先、其他窗口和陈旧会话被拒、事件订阅隔离、生产 CSP 生效；拒绝时处理函数调用次数为零。 |
| IPC 模式 | 同一示例应用分别按 Brownfield 和 Isolation 构建 | 在 Windows 11、Ubuntu Wayland 和 Ubuntu X11 三组环境中各跑两种模式。验证默认配置、显式切换、命令与事件往返；同一 scope 拒绝在两种模式均生效。Isolation 另测策略独立拒绝、原始明文直调、篡改或重放信封、跨窗口复用、重载后旧密钥、缺失隔离产物及引导失败；失败均不得调用处理函数或自动退回 Brownfield。 |
| 插件契约 | 可安装的 notes wheel 及示例应用 | dev 与打包应用均可读取已授权笔记；未启用插件不导入；依赖环与未知权限在构建时定位；setup 失败可回收，关闭顺序可验证。 |
| 工作进程 | 前端使用相同命令接口执行隔离任务 | 模拟 worker 异常退出，窗口继续响应；原请求收到失败；新请求可启动新 worker；退出应用后子进程已回收。 |
| 打包验收 | Windows 和 Ubuntu 各自的发行产物 | 在无开发环境的干净系统中验证私有解释器路径、断网启动、多进程、动态导入、包数据读取及 NumPy 原生运算。 |

首版发布须取得三组通过记录：Windows 11 x64、Ubuntu 24.04 x86_64 的 Wayland 会话、Ubuntu 24.04 x86_64 的 X11 会话。Ubuntu 两组使用同一份安装包，分别验证启动、建窗、页面加载、命令往返和退出。记录 GTK 实际使用的显示后端，确保 Wayland 测试覆盖原生 Wayland 路径。

首次实现应先在两端跑通“原生窗口 → 本地页面 → Python 命令 → 页面结果”，再验证含原生扩展的打包应用。两条路径都通过后再扩展桌面 API。双平台原生桥与安装包的实测结果、平台专属用例和待验证条件见[发行与验收](release.md)。
