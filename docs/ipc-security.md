# IPC 与权限边界

0.4.0 的发送、订阅、资源作用域和文档撤销示例见[定向事件与资源](ipc-resources.md)。[动态窗口](desktop-api.md)按标签与实例校验，创建子窗口不继承调用者授权。

系统 WebView 承载页面，Python 宿主持有窗口和当前文档会话，负责命令分派、订阅和资源回收。窗口标签可跨重载复用，会话 ID 随文档更新。记录或追踪命令时使用 **会话 ID 与请求 ID 的组合**，两个窗口的首个请求都可能编号为 1。

应用页面、SDK 和隔离帧的主机名可在 [`security.origins`](configuration.md) 中指定。框架用配置生成加载地址和消息目标，能力表仍以 `app` 标识已验证的应用文档。导入 `@serpens-app/api` 沿用页面已有的会话和权限。

## Brownfield

1. 宿主确认受信任的顶层应用文档，建立会话并交付 bootstrap。SDK 发送 hello，收到 ready 后发送排队的请求。
2. 页面调用 invoke 或 listen。WebView2 通过原生消息回调上行。WebKitGTK 和实验性 WKWebView 宿主由命名脚本世界中的消息处理器上行，宿主核对当前文档的绑定。
3. 核心校验会话、字段、权限及 scope。命令被接受后才进入处理函数或启动 worker。
4. WebView2 向当前文档投递完成消息或事件。两个 WebKit 宿主通过当前文档挂起的 receive 返回消息，SDK 就绪且宿主绑定完成后开始接收。导航撤销旧 receive，防止新文档领取旧结果。

## Isolation

应用通过 `[security.ipc]` 下的 `mode = "isolation"` 选择此模式，提供独立的 `frame/index.html` 和 `frame/frame.js`。应用命令、SDK 调用和能力清单沿用 Brownfield 配置。

1. 宿主为文档创建独立来源的沙箱 iframe 和会话密钥。Windows 用具体 WebView2 Frame、随机帧名和导航 ID 绑定目标，在该帧内执行初始化。WebKit 宿主的私有脚本世界核对宿主创建的 iframe、来源和一次性探针，密钥通过该帧挂起的原生回复交付。顶层页面通过跨来源消息与帧通信。
2. SDK 将请求交给该帧。策略可以在此拒绝请求。接受的请求由帧使用 Web Crypto 生成 AES-GCM 信封，上行转发至核心。认证关联协议版本、窗口实例、会话、方向与递增序号。WebKit 的 receive 也要认证。
3. 核心验证信封、检查序号，再对解封后的命令或订阅执行完整授权。成功的信封只能使用一次。结果和事件仍经对应文档的下行通道交付；允许页面读取的业务结果对该页面可见。
4. 隔离帧被移除或文档退役时撤销会话。缺失策略资源会阻止 Isolation 启动。握手或认证失败的请求不能进入业务处理函数。[原生桥回归](../tests/e2e/test_bridge.py) · [信封契约](../tests/contracts/test_isolation.py)

## 能力、作用域与信任

能力规则匹配宿主确定的窗口标签、平台（`windows`、`linux` 或开发版的 `macos`）与逻辑来源 `app`。命令所需权限由注册表决定，scope 按字符串精确匹配。开发版的 `each-of` 仅适用于进程内命令，按同一权限逐项检查非空字符串数组，拒绝空数组和重复值。任一项被拒，整批不会进入处理函数。匹配规则中的 deny 优先，其他对象只有命中 allow 才能访问。权限组会在加载时展开，未知权限和组循环会导致配置失败。[示例能力表](../examples/notes/capabilities.toml)

| 请求 | 核心裁决与效果 |
| --- | --- |
| main 读取 personal 的笔记 42 | 允许，处理函数按集合和 ID 取记录 |
| settings 读取同一笔记 | 拒绝，处理函数和 worker 均不启动 |
| main 读取 private | 范围拒绝，即使知道记录 ID 也无法读取 |
| 订阅 notes.changed | 独立检查 notes:observe 和过滤集合，投递时再核对授权 |
| main 读取 personal 中的 policy-denied | 示例隔离策略提前拒绝。Brownfield 下按常规查询，得到 NOT_FOUND |

Python 插件和 worker 以当前用户身份运行。能力系统约束页面能触发的操作；插件作者仍须在文件、数据库等实际资源访问处使用已授权的对象。Isolation 的策略代码与核心、已启用的插件同属应用信任边界。替换示例策略时需保留来源与所属父窗口验证、握手及认证行为。[策略代码](../examples/notes/frame/frame.js)

## 开发版的外部启动事件

Windows 安装版将文件和 URL 分为 `serpens.activation.file` 与 `serpens.activation.url`。分别用 `serpens:open-file` 和 `serpens:open-url` 按 `route` 精确授权。窗口由 `app.activation.window` 指定，权限仍由宿主核对。文件路径、URL 查询参数和片段均来自外部，业务不得直接将它们作为调用指令。接收文件路径不授权读取内容。详见[配置、重载和确认](activation.md)。

## 开发版的窗口与托盘权限

窗口操作使用 `serpens:window-control` 按动作授权，应用信息使用 `serpens:app-info` 按字段授权。托盘菜单窗口需要 `serpens:tray-action`，只能操作配置指定的菜单与主窗口。自绘菜单与主窗口使用各自的会话，能力文件不自动复制授权。示例见[独立菜单窗口](windows-and-tray.md)。

## 错误定位

`ISOLATION_DENIED` 来自帧策略，`PERMISSION_DENIED` 来自核心授权，`INVALID_ARGUMENT` 表示操作或载荷不符合协议，`NOT_FOUND` 表示查询未取得结果。`BUSY` 表示容量已满，`CANCELLED` 表示请求取消，`IPC_TIMEOUT` 表示 SDK 等待超时。定位问题时先按会话和请求查看策略、核心裁决、handler 或 worker 记录，再核对页面收到的终态。[协议实现](../src/serpens/ipc/protocol.py)
