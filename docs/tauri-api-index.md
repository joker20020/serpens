# Tauri 2 前端 API 逐项核对

配合[桌面能力对照](tauri-parity.md)阅读。核对基准为 [@tauri-apps/api 2.13.0](https://www.npmjs.com/package/@tauri-apps/api/v/2.13.0) 的 TypeScript 声明与 [Serpens 0.4.0 开发版](../packages/api/src/)。这里只核对面向应用作者的前端操作。平台实测范围、Python 能力、官方插件与安装包格式见主表。

[实施计划](desktop-parity-plan.md)按模块分配任务。阶段 13 负责 core、event 和 mocks，阶段 14 负责 dpi、window、webview 和 webviewWindow，阶段 15 负责 app、image、menu、path 和 tray。内置事件由阶段 13–14 联合验收。

## 统计方法

从 npm tarball 的 12 个入口模块及 menu 子模块提取函数、类构造器、方法和访问器名称。按声明位置计数，重载和同名读写访问器合并。继承或转导出的成员只在原声明处列出。忽略私有、受保护、标记 `@ignore` 的成员以及非公开的菜单辅助函数。普通属性、类型、枚举值和配置项不计入总数。枚举事件另列。

共 313 个名称，其中 26 个有对应操作，8 个受限，276 个缺失，3 个为移动端专用。数量用于跟踪接口缺口，无法衡量功能完成百分比。

- **对应** 表示有对应的常用操作。Serpens 仍需要自己的参数、权限和平台支持，目录可能返回 `null`。
- **受限** 表示只覆盖部分用途。`invoke` 使用 Serpens 的 JSON 协议，`isSerpens` 用于识别本框架的宿主。`listen` 和 `once` 要求已注册主题和作用域，回调只接收负载。`app.exit` 仅有菜单窗口的授权退出入口。`Window.getCurrent` 对应模块函数 `getCurrentWindow()`。`close` 缺少关闭拦截，`startDragging` 依赖原生鼠标事件。
- **缺失** 表示缺少相应公开前端接口。例如，原生托盘的打开和退出、自定义 WebView 菜单以及 Python 注册项均无法取代通用 `TrayIcon`、`Menu` 对象。配置多个窗口也不代表支持运行时创建。
- **移动端** 仅记录，暂缓实现。

## 复核方式

在仓库根目录运行下列命令。使用独立目录解压用于比对的官方声明，应用无须安装 Tauri。脚本比对声明名称、事件、版本和计数，功能与授权语义需要结合实现和原生测试人工确认。

```bash
npm ci --prefix packages/api
npm install --ignore-scripts --no-save --prefix .artifacts/tauri-check @tauri-apps/api@2.13.0
node scripts/check-tauri-api.mjs .artifacts/tauri-check/node_modules/@tauri-apps/api
```

## 接口明细

| 模块或类型 | 状态 | 名称 |
| --- | --- | --- |
| `app` | 对应 | `getVersion`、`getName`、`getIdentifier` |
| `app` | 受限 | `exit` |
| `app` | 缺失 | `getTauriVersion`、`show`、`hide`、`fetchDataStoreIdentifiers`、`removeDataStore`、`fetchProfileIdentifiers`、`removeProfile`、`defaultWindowIcon` |
| `app` | 缺失 | `setTheme`、`setDockVisibility`、`getBundleType`、`supportsMultipleWindows` |
| `app` | 移动端 | `onBackButtonPress` |
| `core` | 受限 | `invoke`、`isTauri` |
| `core` | 缺失 | `transformCallback`、`addPluginListener`、`checkPermissions`、`requestPermissions`、`convertFileSrc` |
| `core.Channel` | 缺失 | `constructor`、`onmessage`、`[SERIALIZE_TO_IPC_FN]`、`toJSON` |
| `core.PluginListener` | 缺失 | `constructor`、`unregister` |
| `core.Resource` | 缺失 | `rid`、`constructor`、`close`、`[Symbol.asyncDispose]` |
| `dpi.LogicalPosition` | 缺失 | `constructor`、`toPhysical`、`round`、`[SERIALIZE_TO_IPC_FN]`、`toJSON` |
| `dpi.LogicalSize` | 缺失 | `constructor`、`toPhysical`、`round`、`[SERIALIZE_TO_IPC_FN]`、`toJSON` |
| `dpi.PhysicalPosition` | 缺失 | `constructor`、`toLogical`、`round`、`[SERIALIZE_TO_IPC_FN]`、`toJSON` |
| `dpi.PhysicalSize` | 缺失 | `constructor`、`toLogical`、`round`、`[SERIALIZE_TO_IPC_FN]`、`toJSON` |
| `dpi.Position` | 缺失 | `constructor`、`toLogical`、`toPhysical`、`[SERIALIZE_TO_IPC_FN]`、`toJSON` |
| `dpi.Size` | 缺失 | `constructor`、`toLogical`、`toPhysical`、`[SERIALIZE_TO_IPC_FN]`、`toJSON` |
| `event` | 受限 | `listen`、`once` |
| `event` | 缺失 | `emit`、`emitTo` |
| `image` | 缺失 | `transformImage` |
| `image.Image` | 缺失 | `new`、`fromBytes`、`fromPath`、`rgba`、`size` |
| `menu.CheckMenuItem` | 缺失 | `new`、`text`、`setText`、`isEnabled`、`setEnabled`、`setAccelerator`、`isChecked`、`setChecked` |
| `menu.IconMenuItem` | 缺失 | `new`、`text`、`setText`、`isEnabled`、`setEnabled`、`setAccelerator`、`setIcon` |
| `menu.Menu` | 缺失 | `new`、`default`、`append`、`prepend`、`insert`、`remove`、`removeAt`、`items` |
| `menu.Menu` | 缺失 | `get`、`popup`、`setAsAppMenu`、`setAsWindowMenu` |
| `menu.MenuItem` | 缺失 | `new`、`text`、`setText`、`isEnabled`、`setEnabled`、`setAccelerator` |
| `menu.MenuItemBase` | 缺失 | `id` |
| `menu.PredefinedMenuItem` | 缺失 | `new`、`text`、`setText` |
| `menu.Submenu` | 缺失 | `new`、`text`、`setText`、`isEnabled`、`setEnabled`、`append`、`prepend`、`insert` |
| `menu.Submenu` | 缺失 | `remove`、`removeAt`、`items`、`get`、`popup`、`setAsWindowsMenuForNSApp`、`setAsHelpMenuForNSApp`、`setIcon` |
| `mocks` | 缺失 | `mockIPC`、`mockWindows`、`mockConvertFileSrc`、`clearMocks` |
| `path` | 对应 | `appConfigDir`、`appDataDir`、`appCacheDir`、`audioDir`、`desktopDir`、`documentDir`、`downloadDir`、`videoDir` |
| `path` | 缺失 | `appLocalDataDir`、`cacheDir`、`configDir`、`dataDir`、`executableDir`、`fontDir`、`homeDir`、`localDataDir` |
| `path` | 缺失 | `pictureDir`、`publicDir`、`resourceDir`、`resolveResource`、`resolveExternalBin`、`runtimeDir`、`templateDir`、`appLogDir` |
| `path` | 缺失 | `tempDir`、`sep`、`delimiter`、`resolve`、`normalize`、`join`、`dirname`、`extname` |
| `path` | 缺失 | `basename`、`isAbsolute` |
| `tray.TrayIcon` | 缺失 | `getById`、`removeById`、`new`、`setIcon`、`setNativeIcon`、`setMenu`、`setTooltip`、`setTitle` |
| `tray.TrayIcon` | 缺失 | `setVisible`、`setTempDirPath`、`setIconTemplated`、`setIconAsTemplate`、`setIconWithAsTemplate`、`setMenuOnLeftClick`、`setShowMenuOnLeftClick`、`setShowMenuOnRightClick` |
| `tray.TrayIcon` | 缺失 | `showMenu` |
| `webview` | 缺失 | `getCurrentWebview`、`getAllWebviews` |
| `webview.Webview` | 缺失 | `constructor`、`getByLabel`、`getCurrent`、`getAll`、`listen`、`once`、`emit`、`emitTo` |
| `webview.Webview` | 缺失 | `position`、`size`、`close`、`setSize`、`setPosition`、`setFocus`、`setAutoResize`、`hide` |
| `webview.Webview` | 缺失 | `show`、`setZoom`、`reparent`、`clearAllBrowsingData`、`setBackgroundColor`、`onDragDropEvent` |
| `webviewWindow` | 缺失 | `getCurrentWebviewWindow`、`getAllWebviewWindows` |
| `webviewWindow.WebviewWindow` | 缺失 | `constructor`、`getByLabel`、`getCurrent`、`getAll`、`listen`、`once`、`setBackgroundColor` |
| `window` | 对应 | `getCurrentWindow` |
| `window` | 缺失 | `getAllWindows`、`currentMonitor`、`primaryMonitor`、`monitorFromPoint`、`availableMonitors`、`cursorPosition` |
| `window.CloseRequestedEvent` | 缺失 | `constructor`、`preventDefault`、`isPreventDefault` |
| `window.Window` | 对应 | `isMaximized`、`isDecorated`、`isVisible`、`title`、`setTitle`、`maximize`、`unmaximize`、`toggleMaximize` |
| `window.Window` | 对应 | `minimize`、`unminimize`、`show`、`hide`、`setDecorations`、`setFocus` |
| `window.Window` | 受限 | `getCurrent`、`close`、`startDragging` |
| `window.Window` | 缺失 | `constructor`、`getByLabel`、`getAll`、`getFocusedWindow`、`listen`、`once`、`emit`、`emitTo` |
| `window.Window` | 缺失 | `scaleFactor`、`innerPosition`、`outerPosition`、`innerSize`、`outerSize`、`isFullscreen`、`isMinimized`、`isFocused` |
| `window.Window` | 缺失 | `isResizable`、`isMaximizable`、`isMinimizable`、`isClosable`、`theme`、`isAlwaysOnTop`、`center`、`requestUserAttention` |
| `window.Window` | 缺失 | `setResizable`、`setEnabled`、`isEnabled`、`setMaximizable`、`setMinimizable`、`setClosable`、`destroy`、`setShadow` |
| `window.Window` | 缺失 | `setEffects`、`clearEffects`、`setAlwaysOnTop`、`setAlwaysOnBottom`、`setContentProtected`、`setSize`、`setMinSize`、`setMaxSize` |
| `window.Window` | 缺失 | `setSizeConstraints`、`setPosition`、`setFullscreen`、`setFullscreenOnMonitor`、`setSimpleFullscreen`、`setFocusable`、`setIcon`、`setSkipTaskbar` |
| `window.Window` | 缺失 | `setCursorGrab`、`setCursorVisible`、`setCursorIcon`、`setBackgroundColor`、`setCursorPosition`、`setIgnoreCursorEvents`、`startResizeDragging`、`setBadgeCount` |
| `window.Window` | 缺失 | `setBadgeLabel`、`setOverlayIcon`、`setProgressBar`、`setVisibleOnAllWorkspaces`、`setTitleBarStyle`、`setTheme`、`onResized`、`onMoved` |
| `window.Window` | 缺失 | `onCloseRequested`、`onDragDropEvent`、`onFocusChanged`、`onScaleChanged`、`onThemeChanged` |
| `window.Window` | 移动端 | `activityName`、`sceneIdentifier` |

## 内置事件

[TauriEvent](https://v2.tauri.app/reference/javascript/api/namespaceevent/) 的 16 个内置事件均缺少可供 Serpens 前端直接订阅的同等宿主事件。自定义主题、DOM 事件、Python 生命周期回调与 WebView 内部消息各有独立的触发条件。

| 类别 | 尚缺的前端事件 |
| --- | --- |
| 生命周期 | WINDOW_CREATED、WINDOW_CLOSE_REQUESTED、WINDOW_DESTROYED、WEBVIEW_CREATED |
| 尺寸和外观 | WINDOW_RESIZED、WINDOW_MOVED、WINDOW_SCALE_FACTOR_CHANGED、WINDOW_THEME_CHANGED |
| 激活状态 | WINDOW_FOCUS、WINDOW_BLUR、WINDOW_SUSPENDED、WINDOW_RESUMED |
| 拖放 | DRAG_ENTER、DRAG_OVER、DRAG_DROP、DRAG_LEAVE |
