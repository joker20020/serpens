# 窗口、WebView、菜单与托盘 API

本文使用 `@serpens-app/api` 的子路径导入，示例在 Windows 11 的 WebView2 中运行。创建脚手架项目后，保留模板的基础配置，按需要给发起请求的窗口添加权限。Brownfield 和 Isolation 使用相同的操作名和宿主校验。

## 从主窗口打开面板

在 `src-serpens/serpens.toml` 的现有 `[app]` 中修改以下两项。

```toml
windows = ["main", "panel"]
deferred_windows = ["panel"]
```

`windows` 列出所有允许的标签。`deferred_windows` 只接受已声明的次窗口，启动时跳过这些标签。主窗口和独立托盘菜单窗口不能延后创建。所有视图都加载项目自己的前端入口，按窗口标签决定路由。前端不能传入任意导航地址。

把下列授权放到 `src-serpens/capabilities.toml` 中匹配 `main` 的 `[[capabilities]]` 下。如果已有同一权限，请合并到原来的 `allow` 列表。对 `panel` 的授权单独配置，它不会继承创建者的权限。

```toml
[[capabilities.grants]]
permission = "serpens:window-manage"
allow = [
  "list", "get:panel", "create:panel", "set-title:panel", "set-size:panel",
  "set-position:panel", "scale-factor:panel", "set-focus:panel", "close:panel",
  "available-monitors", "current-monitor"
]
```

```ts
import { Window, availableMonitors } from "@serpens-app/api/window"
import { LogicalSize } from "@serpens-app/api/dpi"

export async function openPanel() {
  const panel = await Window.getByLabel("panel") ?? await Window.create("panel")
  await panel.setTitle("预览")
  const size = new LogicalSize(480, 320).toPhysical(await panel.scaleFactor())
  await panel.setSize(size)
  await panel.setFocus()
  return { panel, displays: await availableMonitors() }
}
```

`create` 返回原生窗口句柄，前端文档可能尚未握手。调用 `await panel.info()` 可读取 `ready`。需要网页已就绪的操作如缩放内容，可让面板在初始化后主动发送业务事件。标签冲突会失败，销毁后可重建。同名新窗口的 `instance` 不同，旧句柄调用会返回 `STALE_WINDOW`。实例标识不代替权限。

| 场景 | 调用和授权 |
| --- | --- |
| 当前窗口 | `getCurrentWindow()` 的 `setTitle()`、`setDecorations()`、`minimize()`、`show()`、`close()` 等沿用 `serpens:window-control`，如 `set-title`。扩展方法使用 `serpens:window-manage`，如 `set-size` |
| 查找 | `Window.getAll()`、`Window.getFocusedWindow()`、`getCurrentWindow().info()` 和 `Window.getByLabel("panel")` 分别需要 `list`、`focused`、`current` 和 `get:panel` |
| 其他窗口 | 查找、创建或枚举返回的句柄使用 `serpens:window-manage` 的 `操作:标签`。例如 `panel.show()` 要求 `show:panel`。同一条调用不会自动获得对其他实例的控制 |
| 从属窗口 | `Window.create("panel", "child")` 需要 `child:panel`。调用 `panel.reparent()` 将调用者设为新父窗口，需要 `reparent:panel`。仅允许延后创建的目标，禁止所有权循环 |
| 内嵌 WebView | `Webview.create("panel")` 需要 `webview:panel`。每个子视图有独立的 WebView 与 IPC 会话。Windows 使用子 HWND，GTK 和 macOS 支持在顶层应用窗口内嵌入一层，不接受托盘菜单窗口作父窗口。可用 `setPosition`、`setSize` 和 `setZoom` 布局，`setAutoResize(true)` 自动填满父窗口，需要 `set-auto-resize:panel` |
| 系统级关闭 | `close()` 走正常关闭流程，`destroy()` 直接销毁。给前端开放强制销毁前请考虑未保存内容 |

`@serpens-app/api/webviewWindow` 提供 `WebviewWindow`、`getCurrentWebviewWindow` 与 `getAllWebviewWindows`。`@serpens-app/api/webview` 中的 `getAllWebviews()` 列出每个宿主对应的 WebView，包括嵌入项。

## 坐标和原生状态

宿主接口使用整数物理像素。使用 `LogicalPosition`、`LogicalSize` 的 `toPhysical(scale)` 转换逻辑值。顶层位置使用桌面坐标，可为负数。嵌入视图的位置相对父窗口客户区，GTK 要求横纵坐标都非负。尺寸范围为 1 至 32767，网页缩放范围为 0.25 至 5。移动到新的显示器后重新读取缩放系数。

- `availableMonitors()`、`primaryMonitor()`、`currentMonitor()`、`monitorFromPoint(x,y)`、`cursorPosition()` 分别使用同名短横线操作名，如 `monitor-from-point`。工作区 `workArea` 不含任务栏。有些显示服务不提供主屏标识或工作区，字段可能为 `null`。
- `innerSize()` 返回内容尺寸，`outerSize()` 包含系统边框。使用 `setSizeConstraints(min, max)` 设置最小和最大尺寸，用 `null` 清除。可用 `setFullscreenOnMonitor(name)` 切换屏幕，`setFullscreen(false)` 恢复。
- 额外的窗口操作按方法名转换为短横线，例如 `setAlwaysOnTop` 对应 `set-always-on-top`。例外是 `requestUserAttention()` 使用 `request-attention`。所有允许的操作与参数检查见 [desktop.py](../src/serpens/desktop.py)。
- Windows 支持 `setEffects("mica" | "acrylic" | "tabbed")`、`clearEffects()`、`setShadow()`、`setProgressBar()`、`setOverlayIcon()` 和 `setContentProtected()`。效果依赖系统版本与桌面设置。WebView2 背景支持 `#RRGGBB`，或使用末尾 `00`、`FF` 表示透明或不透明。网页 CSS 的背景仍可能覆盖底色。设置 WebView 的底色不会令整个桌面窗口透明。
- Python 命令中 `context.window` 提供 `inner_size()`、`outer_size()`、`outer_position()`、`set_position(x, y)`、`set_size(width, height)`、`set_outer_size(width, height)`、`current_monitor()`、`available_monitors()`、`scale_factor()`、`center()`、`set_fullscreen(bool)` 和 `set_always_on_top(bool)`。返回 `concurrent.futures.Future`，异步命令可用 `await asyncio.wrap_future(context.window.inner_size())`。避免在 UI 线程阻塞等待。

## 事件与关闭拦截

系统事件使用独立的 `serpens:system-listen`。以下片段给当前窗口监听大小和关闭请求的权限。将 `prevent-close` 合并到现有的窗口管理授权。

```toml
[[capabilities.grants]]
permission = "serpens:system-listen"
allow = ["tauri://resize", "tauri://close-requested"]

[[capabilities.grants]]
permission = "serpens:window-manage"
allow = ["prevent-close"]
```

```ts
import { getCurrentWindow } from "@serpens-app/api/window"

const win = getCurrentWindow()
let dirty = true
const unlisten = await win.onCloseRequested(async event => {
  if (dirty) await event.preventDefault()
})
// 保存成功后设置 dirty = false。组件卸载时解除监听。
await unlisten()
```

关闭请求有效期为两秒。需要确认时先取消本次请求，待用户确认后再调用 `close()`。没有监听者时沿用原生关闭流程。`destroy()` 和应用退出不等待此回调。

`onMoved`、`onResized`、`onScaleChanged`、`onThemeChanged` 对应 `tauri://move`、`tauri://resize`、`tauri://scale-change`、`tauri://theme-changed`。`onFocusChanged` 要同时授权 `tauri://focus` 与 `tauri://blur`。使用 `onDragDropEvent` 时为接收窗口授予 `tauri://drag-enter`、`tauri://drag-over`、`tauri://drag-drop`、`tauri://drag-leave`。只有给窗口授权拖放事件，宿主才会安装原生文件拖放处理器。Windows 使用 OLE，Ubuntu 的 Wayland 和 X11 均使用 GTK 4 的 `DropTarget`，macOS 使用 AppKit 的 `NSDraggingDestination`。授权后原生处理器可能接管浏览器的外部文件拖放。

```ts
const stopDrop = await getCurrentWindow().onDragDropEvent(event => {
  if (event.type === "drop") console.log(event.position, event.paths)
})
// 卸载组件时调用 await stopDrop()
```

进入和投放事件携带 `paths` 以及 `position`。悬停只发送坐标，离开不附带路径或坐标。坐标以内容区域左上角为原点，单位为物理像素，不依赖合成器提供全局坐标。GTK 异步加载文件列表，鼠标进入和事件到达之间可能有短暂延迟。WebKit 仅接收本地文件路径，每次最多 32 项，路径总长最多 4000 个字符。授权按事件分别检查，重载后旧拖放会话失效。事件提供的文件名仍需校验，文件读写须单独授权。

在当前文档注册 `listen`、`once`。业务事件 `emit` 与 `emitTo` 沿用 event 模块的发送和接收权限，发送源始终来自实际文档。

## 原生菜单和常驻托盘

各平台的动态菜单与动态托盘按创建文档管理。静态最小化到托盘和独立托盘面板仍按[原配置](windows-and-tray.md)工作。下面示例允许同一组菜单项安装到窗口和托盘，并接收勾选事件。

```toml
[[capabilities.grants]]
permission = "serpens:menu"
allow = ["install", "remove"]

[[capabilities.grants]]
permission = "serpens:menu-listen"
allow = ["preview"]

[[capabilities.grants]]
permission = "serpens:tray"
allow = ["create", "update", "remove"]

[[capabilities.grants]]
permission = "serpens:tray-listen"
allow = ["status"]
```

```ts
import { Menu, Submenu, CheckMenuItem } from "@serpens-app/api/menu"
import { TrayIcon } from "@serpens-app/api/tray"

export async function installMenu() {
  const preview = await CheckMenuItem.new({
    id: "preview", text: "预览", checked: false, accelerator: "Ctrl+P"
  })
  const group = await Submenu.new({id: "view", text: "视图"}, [preview])
  const menu = await Menu.new([group])
  const stop = await preview.onSelected(item => console.log(item.checked))
  await menu.setAsWindowMenu()
  const tray = await TrayIcon.new({id: "status", tooltip: "预览", menu})
  const stopTray = await tray.onEvent(event => console.log(event.kind, event.x, event.y))
  return async () => {
    await stopTray()
    await stop()
    await tray.close()
    await menu.close()
  }
}
```

- `menu.setAsAppMenu()` 需要 `install-app`，应用到现有和后续创建的顶层应用窗口，事件交给创建文档。移除需要 `remove-app`。窗口级菜单使用 `install` 和 `remove`。上下文菜单 `menu.popup(position?)` 使用 `popup`。
- 菜单支持 `MenuItem`、`CheckMenuItem`、`IconMenuItem`、`Submenu` 和 `PredefinedMenuItem.separator()`。可用 `insert`、`append`、`prepend`、`remove`、`removeAt` 更新菜单。每棵树的 ID 必须唯一，最多 256 项，子菜单最多嵌套六层。使用 `PredefinedMenuItem.new({id: "hide", item: "Hide"})` 绑定 Minimize、Maximize（切换）、Hide、CloseWindow、Quit 或 Separator。每个动作需要相应 ID 的 `serpens:menu-listen` 和独立窗口操作或应用退出授权。用完单项调用 `await item.close()`。`Menu.default()` 创建 Window 子菜单，监听 ID 为 `default-Minimize`、`default-Maximize`、`default-CloseWindow`、`default-Quit`，由菜单 `close()` 统一释放。菜单栏快捷键为 Ctrl、Alt、Shift 组合加字母或数字，或 F1 至 F24，只在目标窗口有焦点时生效。
- `TrayIcon.getById`、`removeById`、`showMenu` 分别要求 `get`、`remove`、`popup`。通过 `update` 修改图标、提示、显示状态、菜单和左右键弹出策略。默认右键弹出。每个文档最多 16 个动态图标。图标文件相对于 `src-serpens/icons/`，Windows 仅接受现有的 ICO 文件，例如 `serpens.ico`。
- Linux 和 macOS 读取 `icons/` 下的 PNG。macOS 可用 `setNativeIcon()` 选择系统图标，`setIconAsTemplate()` 切换模板渲染。用 `setIconTemplated(file)` 或 `setIconWithAsTemplate(file, flag)` 在一次更新中同时替换图标和模板标记。`setTitle()` 更新 macOS 状态栏文字或 Linux 的 StatusNotifierItem 标题，桌面环境决定展示方式。
- 在 macOS 菜单安装完成后，调用子菜单的 `setAsWindowsMenuForNSApp()` 或 `setAsHelpMenuForNSApp()` 指定系统菜单角色。需要 `serpens:menu` 的 `windows-menu` 或 `help-menu`。重新安装菜单后请重新指定。macOS 的窗口级菜单在窗口成为键盘焦点窗口时接入应用菜单栏。
- Linux 的常驻图标通过独立 D-Bus 连接注册到 StatusNotifierWatcher。默认使用内存图像，`setTempDirPath()` 仅允许设置为当前应用缓存目录。设置后会在该目录下为图标创建专用临时子目录，并在图标替换或释放时清理。注入任意外部目录会失败。桌面无观察器时注册会失败。Linux 由桌面环境显示 D-Bus 菜单，应用主动请求的 GTK 弹出菜单还需要一个可见窗口，位置使用该窗口内的相对坐标。
- 主动调用 `close()` 释放资源。文档刷新、渲染器失效或窗口关闭时宿主也会清理所属菜单和托盘。托盘事件按图标 ID 授权，菜单事件按菜单项 ID 授权。

## 应用信息和控制

`@serpens-app/api/app` 的 `getName`、`getVersion`、`getIdentifier`、`getSerpensVersion`、`getBundleType`、`supportsMultipleWindows` 与 `defaultWindowIcon` 使用 `serpens:app-info` 的 `name`、`version`、`identifier`、`framework-version`、`bundle-type`、`supports-multiple-windows` 和 `default-icon`。图标缺失或达到 45000 字节返回 `null`，解码还需 `serpens:resource` 的 `create`、`write`、`image`、`close`。用完图像请调用 `close()`。

`serpens:app-control` 分别控制 `show`、`hide`、`exit`、`set-theme`、`set-dock-visibility`。`fetchProfileIdentifiers()` 和 `fetchDataStoreIdentifiers()` 使用 `profiles`，仅列出当前宿主持有的存储。Windows 返回当前 WebView2 的配置名称，GTK 使用共享网络会话的 `default`，macOS 每个 WKWebView 使用独立临时存储，以窗口标签标识。`clearProfile(id?)`、`removeProfile(id)`、`removeDataStore(id)` 和 `Webview.clearAllBrowsingData()` 使用 `clear-profile`。此操作清除当前浏览配置的全部浏览数据，会影响共享同一配置的窗口。传入其他配置标识会失败。宿主保留配置目录。只给确实需要执行这项操作的受信页面授权。

## 平台边界与验证

| 能力 | 原生实现与限制 |
| --- | --- |
| Windows 11 / WebView2 | 动态顶层窗口、嵌入 WebView、显示器、菜单栏、动态图标、关闭拦截、文件拖放和当前浏览配置管理。显示器热插拔、实际鼠标拖放、DWM 视觉效果及多屏焦点切换仍需交互验收 |
| Ubuntu / GTK 4 | 动态顶层窗口、从属窗口、可调整大小、缩放、显示器、全屏、动态菜单、状态栏图标和当前浏览数据清理。桌面合成器控制窗口位置，程序不能保证绝对定位。Wayland 和 X11 通过虚拟显示器验收，实体桌面待复核 |
| macOS / AppKit | 动态顶层窗口、从属窗口、窗口定位与尺寸、缩放、主题、Dock 显隐和角标、标题栏样式、跨工作区显示、`setSimpleFullscreen()` 无边框全屏、菜单、状态栏图标和当前浏览数据清理。角标作用于应用。每项的验证范围见[验收记录](desktop-acceptance.md) |
| WebKit 宿主 | 支持在非菜单顶层窗口内嵌入一层 WebView，GTK 的嵌入位置不能为负数。GTK 与 AppKit 的拖放验收使用原生文件列表和粘贴板驱动回调，实际鼠标拖放仍需目标桌面验证。未实现的调用返回 `UNSUPPORTED`。已有静态托盘配置不受影响 |

Ubuntu 的 `setBadgeCount` 和 `setProgressBar` 使用 [LauncherEntry](https://github.com/micheleg/dash-to-dock/blob/master/launcherAPI.js) 发送应用级提示。同一个应用的窗口共享以 `app.id` 匹配的桌面入口。需要分别授予 `serpens:window-manage` 的 `set-badge-count` 和 `set-progress-bar`。计数为零或 `null` 时隐藏角标，进度范围为 0 到 100，仅支持 `normal` 和 `none`。正常退出时清除提示。发送成功只表示 D-Bus 已接收请求，桌面需支持该协议并匹配安装的桌面文件才能显示。X11 另支持[跳过任务栏和请求注意](https://docs.gtk.org/gdk4-x11/class.X11Surface.html)，由窗口管理器决定实际响应。Wayland 不提供这些 X11 操作。

专项验证位于 [Ubuntu 启动栏](../tests/platforms/test_linux_launcher.py)、 [WebKit 拖放](../tests/platforms/test_unix_drop.py)、[GTK 与 AppKit](../tests/platforms/test_unix_menus.py)、[Linux D-Bus 托盘](../tests/e2e/test_linux_tray.py)、[Windows E2E](../tests/e2e/test_desktop_controls.py) 和 [前端测试](../packages/api/test/desktop.test.mjs)。在带桌面会话的 Windows 机器运行下列命令。`SERPENS_TEST_NOTIFY_ICON=1` 会请求真实的可见通知区域图标，需要资源管理器运行。

```powershell
$env:SERPENS_TEST_NOTIFY_ICON = "1"
foreach ($mode in "brownfield", "isolation") {
    uv run pytest tests/e2e/test_desktop_controls.py tests/e2e/test_window_api.py --desktop windows --ipc-mode $mode
}
npm.cmd run build --prefix packages/api
node --test packages/api/test/desktop.test.mjs
```
