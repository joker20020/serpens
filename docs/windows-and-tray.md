# 窗口、系统标题栏和自定义托盘菜单

开发版支持[动态菜单和托盘、窗口创建及受控关闭](desktop-api.md)，可与以下原生菜单或自绘面板组合。

Serpens 0.4.1 修复了 Windows 托盘弹窗显示空白和无边框窗口启用缩放后出现亮条的问题。已有项目请在 `src-serpens/` 中运行 `uv add "serpens-desktop==0.4.1"`，再重新构建应用。若使用本地 wheel，请先检查 `[tool.uv.sources]` 是否仍指向旧包。源码验证见[本地产物指南](release.md#用本地产物验证安装入口)。

## 选择交互方式

- 只需在托盘恢复或退出时，设置 `app.minimize_to_tray = true`。Windows 支持右键，Ubuntu 由桌面面板展示 DBusMenu。无托盘服务时回退为普通最小化。
- 需要增加原生菜单操作时，使用 Python 的 `app.tray_item`。回调运行在 UI 线程，宜立即返回。通过窗口代理提交的操作返回 Future，避免在 UI 线程同步等待。
- 需要用 HTML、Vue 或 React 自定义样式和布局时，配置独立的 `menu_window`。该窗口与主窗口分别握手、分别授权。
- 需要自绘主窗口标题栏时，将 `app.decorations` 设为 `false`，提供自己的拖动区域、最小化、最大化和关闭按钮。默认值为 `true`。该配置只控制边框与标题栏。

## 原生菜单

在应用的 `create_app()` 内、返回 `app` 前注册。每项使用唯一 ID，`open` 和 `exit` 由宿主保留。回调收到当前窗口与应用代理，示例会在托盘操作后重新显示窗口。

```python
@app.tray_item("resume", "继续工作")
def resume(window, application):
    window.show()
    window.set_title("已恢复")
```

```toml
[app]
minimize_to_tray = true

[app.tray]
open_label = "打开"
exit_label = "退出"
```

## 用独立 WebView 模拟托盘菜单

[完整示例](../examples/tray-menu/)包含应用配置、权限、TypeScript 和 CSS。示例使用固定的演示 ID `tray-demo`，合并到现有项目时保留自己的应用 ID、名称和版本。用本地开发版创建一个新的 Vue 项目，将 [main.ts](../examples/tray-menu/main.ts) 与 [tray.css](../examples/tray-menu/tray.css) 放入前端 `src/`，将 [serpens.toml](../examples/tray-menu/serpens.toml) 与 [capabilities.toml](../examples/tray-menu/capabilities.toml) 放入 `src-serpens/`。保留模板的图标、Python 工厂和 SDK。已有应用请按需合并字段。

```toml
[app]
windows = ["main", "popup"]
minimize_to_tray = true
decorations = false

[app.tray]
menu_window = "popup"
menu_width = 260
menu_height = 168
menu_label = "自定义菜单"
```

第一个窗口负责托盘。菜单窗口必须是一个已声明的次级窗口，启动时隐藏且无边框。默认宽 260、高 160。两个窗口加载同一入口，前端按当前窗口标签渲染。调用方不能在控制参数中伪造其他窗口标签。只给菜单窗口授予所需托盘动作，不能仅凭标签判断授予前端权限。

```toml
[[capabilities]]
windows = ["popup"]
platforms = ["windows", "linux", "macos"]
origin = "app"

[[capabilities.grants]]
permission = "serpens:window-control"
allow = ["label"]

[[capabilities.grants]]
permission = "serpens:tray-action"
allow = ["open", "dismiss", "exit"]
```

主窗口需要另配 `label` 及窗口按钮对应的授权。示例中主窗口可调用 `app.ping`，菜单窗口无该权限。只有被指定为菜单的窗口才能使用托盘动作。拒绝规则优先。

```ts
import { getCurrentWindow } from "@serpens-app/api/window";
import { restoreMainWindow, dismissMenu, exitApp } from "@serpens-app/api/tray";

const current = getCurrentWindow();
if (await current.label() === "popup") {
  document.querySelector("#open")?.addEventListener("click", restoreMainWindow);
  document.querySelector("#exit")?.addEventListener("click", exitApp);
  window.addEventListener("keydown", e => {
    if (e.key === "Escape") void dismissMenu();
  });
}
```

Windows 在右键位置附近显示置顶工具窗口，并把边界限制在当前显示器的工作区。Ubuntu 面板可能直接消费右键事件，此时从原生菜单的“自定义菜单”打开。收到 StatusNotifierItem 的 ContextMenu 调用时也会尝试打开。GTK 窗口位置由窗口管理器安排，Wayland 不保证与托盘图标贴合。macOS 实验实现使用状态栏按钮和浮动窗口。[原生测试](../tests/macos/test_host.py)在两种 IPC 模式下分别验证菜单项动作、独立窗口收起与恢复。物理点击、失焦与多屏定位仍需人工复核。失焦隐藏菜单，示例也支持 Esc。退出最后一个普通窗口会结束应用，隐藏菜单不会单独维持进程。

## 前端授权速查

下表对应 `@serpens-app/api/window` 返回的当前窗口代理。权限名为 `serpens:window-control`，只把所需动作写入 allow 数组。

| 方法 | 授权动作 |
| --- | --- |
| `label()`、`title()`、`setTitle(text)` | `label`、`title`、`set-title` |
| `isDecorated()`、`setDecorations(enabled)` | `is-decorated`、`set-decorations` |
| `minimize()`、`unminimize()` | `minimize`、`unminimize` |
| `isMaximized()`、`maximize()`、`unmaximize()`、`toggleMaximize()` | `is-maximized`、`maximize`、`unmaximize`、`toggle-maximize` |
| `isVisible()`、`show()`、`hide()`、`setFocus()` | `is-visible`、`show`、`hide`、`set-focus` |
| `startDragging()`、`close()` | `start-dragging`、`close` |

从 `@serpens-app/api/app` 导入的 `getName()`、`getIdentifier()` 和 `getVersion()` 使用 `serpens:app-info` 权限，分别允许 `name`、`identifier` 和 `version`。托盘的恢复、收起和退出分别需要 `serpens:tray-action` 下的 `open`、`dismiss` 和 `exit`。

Python 后端可在声明 `with_context=True` 的命令内使用 `context.window`。例如在异步命令中用 `await asyncio.wrap_future(context.window.set_decorations(False))`。已导航离开的文档持有的窗口代理会失效。两种 IPC 模式使用相同的动作和能力表。

## Windows 显示与缩放

自定义托盘窗口首次打开、失焦收起和重新打开时，宿主会同步 HWND 和 WebView2 控制器的可见性。应用可在页面处理 Esc 并调用 `dismissMenu()`。页面挂载或按钮存在并不能说明窗口已经绘制。

使用 `decorations = false` 和 `setResizable(true)` 时，需要为该窗口授予 `serpens:window-manage` 的 `set-resizable`。普通窗口的客户区延伸到窗口边缘，系统按显示器 DPI 确定缩放区域。请将可点击控件放在缩放区域内侧。

0.4.1 只限制了最大化时的客户区，原生窗口外框仍可能遮住任务栏并显示白条。开发版已修复此问题。`maximize()` 和 `toggleMaximize()` 会按当前显示器的工作区定位和缩放整个无边框窗口，并保留应用设置的尺寸约束。还原后可以继续拖动四边和四角。需要覆盖整个显示器时使用 `setFullscreen(true)`。修复位于 Python 宿主，已有应用需使用修复后的框架重新构建。

## 验收

分别运行 `npm run serpens -- dev --mode brownfield` 和 `npm run serpens -- dev --mode isolation`。点击最小化，打开托盘菜单，分别检查收起、恢复主窗口和退出。窗口按钮、拖动、键盘、焦点与多显示器边界需要实际交互复核。自动测试见[窗口控制](../tests/e2e/test_window_api.py)和[托盘窗口](../tests/e2e/test_tray_popup.py)。

在可见且未锁屏的 Windows 11 桌面运行[绘制回归](../tests/e2e/test_windows_rendering.py)。启用像素检查后请勿遮挡测试窗口。默认测试检查控制器、页面状态、最大化外框与客户区、全屏切换和八个方向的系统缩放命令。若最大化前能在工作区外定位到系统任务栏，测试还会确认最大化和还原后相同坐标仍命中任务栏。

```powershell
$env:SERPENS_TEST_WINDOW_PIXELS = '1'
foreach ($mode in 'brownfield', 'isolation') {
    uv run --no-sync pytest tests/e2e/test_windows_rendering.py tests/contracts/test_windows_dpi.py --desktop windows --ipc-mode $mode
}
```
