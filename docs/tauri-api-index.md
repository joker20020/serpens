# Tauri 2 前端 API 逐项核对

配合[桌面能力对照](tauri-parity.md)阅读。核对基准为 [@tauri-apps/api 2.13.0](https://www.npmjs.com/package/@tauri-apps/api/v/2.13.0) 的 TypeScript 声明与 [Serpens 0.4.0 开发版](../packages/api/src/)。这里只核对面向应用作者的前端操作。平台实测范围、Python 能力、官方插件与安装包格式见主表。

[实施计划](desktop-parity-plan.md)按模块分配任务。阶段 13 负责 core、event 和 mocks，阶段 14 负责 dpi、window、webview 和 webviewWindow，阶段 15 负责 app、image、menu、path 和 tray。内置事件由阶段 13–14 联合验收。

## 统计方法

从 npm tarball 的 12 个入口模块及 menu 子模块提取函数、类构造器、方法和访问器名称。按声明位置计数，重载和同名读写访问器合并。继承或转导出的成员只在原声明处列出。忽略私有、受保护、标记 `@ignore` 的成员以及非公开的菜单辅助函数。普通属性、类型、枚举值和配置项不计入总数。枚举事件另列。

共 313 个名称，其中 142 个有对应操作，168 个受限，0 个缺失，3 个为移动端专用。这里追踪入口名称和相应用途，不能据此推算跨平台完成率。

- **对应** 表示有对应的常用操作。Serpens 仍需要自己的参数、权限和平台支持，目录可能返回 `null`。
- **受限** 包括改名、授权模型或对象生命周期不同、仅有部分平台实现的操作。每项仍须按目标系统复验。
- **缺失** 表示无公开操作映射。代码中的同名方法只在具备实际适配或等效用途时计入。
- **移动端** 仅记录，暂缓实现。

## 入口映射

| 模块 | 对应入口与差异 |
| --- | --- |
| app | [应用 API](../packages/api/src/app.ts) 的 `getSerpensVersion` 返回框架版本。Profile 与 DataStore 仅能查询并清理当前存储，不能删除任意磁盘目录。Dock 只适用于 macOS |
| core、event、mocks | [IPC 与资源](ipc-resources.md)使用 `isSerpens`、JSON 消息、具有作用域的订阅和插件自己的授权请求。回调不生成 Tauri 内部标识符。模拟桥只覆盖单元测试 |
| dpi、window | [坐标](../packages/api/src/dpi.ts)与[窗口](desktop-api.md)使用 Serpens 序列化标记。创建使用异步 `Window.create`，只能选择预声明标签。平台不适用的操作可能返回 `UNSUPPORTED` |
| webview、webviewWindow | [Webview](../packages/api/src/webview.ts) 包装窗口，WebKit 允许嵌入一层，WebviewWindow 复用 Window。重挂以调用者为父窗 |
| menu、tray | [菜单](../packages/api/src/menu.ts)的基础 ID 由 MenuItem 提供。菜单安装、系统图标、托盘手势及应用专属菜单依赖平台，见[宿主限制](desktop-api.md) |
| image、path | [图像](../packages/api/src/image.ts)按文档管理，文件来源和外部程序仅限声明项。[路径](../packages/api/src/path.ts)采用目标系统语义和异步授权 |

## 复核方式

在仓库根目录运行下列命令。使用独立目录解压用于比对的官方声明，应用无须安装 Tauri。脚本比对声明名称、事件、版本和计数，功能与授权语义需要结合实现和原生测试人工确认。

```bash
npm ci --prefix packages/api
npm install --ignore-scripts --no-save --prefix .artifacts/tauri-check @tauri-apps/api@2.13.0
npm run build --prefix packages/api
node scripts/check-tauri-api.mjs .artifacts/tauri-check/node_modules/@tauri-apps/api --serpens
```

## 接口明细

| 模块或类型 | 状态 | 名称 |
| --- | --- | --- |
| `app` | 对应 | `getVersion`、`getName`、`getIdentifier`、`exit`、`show`、`hide`、`getBundleType`、`supportsMultipleWindows` |
| `app` | 受限 | `getTauriVersion`、`fetchDataStoreIdentifiers`、`removeDataStore`、`fetchProfileIdentifiers`、`removeProfile`、`defaultWindowIcon`、`setTheme`、`setDockVisibility` |
| `app` | 移动端 | `onBackButtonPress` |
| `core` | 受限 | `invoke`、`isTauri`、`transformCallback`、`addPluginListener`、`checkPermissions`、`requestPermissions`、`convertFileSrc` |
| `core.Channel` | 受限 | `constructor`、`onmessage`、`[SERIALIZE_TO_IPC_FN]` |
| `core.Channel` | 对应 | `toJSON` |
| `core.PluginListener` | 受限 | `constructor` |
| `core.PluginListener` | 对应 | `unregister` |
| `core.Resource` | 对应 | `rid`、`close`、`[Symbol.asyncDispose]` |
| `core.Resource` | 受限 | `constructor` |
| `dpi.LogicalPosition` | 对应 | `constructor`、`toPhysical`、`round`、`[SERIALIZE_TO_IPC_FN]`、`toJSON` |
| `dpi.LogicalSize` | 对应 | `constructor`、`toPhysical`、`round`、`[SERIALIZE_TO_IPC_FN]`、`toJSON` |
| `dpi.PhysicalPosition` | 对应 | `constructor`、`toLogical`、`round`、`[SERIALIZE_TO_IPC_FN]`、`toJSON` |
| `dpi.PhysicalSize` | 对应 | `constructor`、`toLogical`、`round`、`[SERIALIZE_TO_IPC_FN]`、`toJSON` |
| `dpi.Position` | 对应 | `constructor`、`toLogical`、`toPhysical`、`[SERIALIZE_TO_IPC_FN]`、`toJSON` |
| `dpi.Size` | 对应 | `constructor`、`toLogical`、`toPhysical`、`[SERIALIZE_TO_IPC_FN]`、`toJSON` |
| `event` | 受限 | `listen`、`once`、`emit`、`emitTo` |
| `image` | 受限 | `transformImage` |
| `image.Image` | 对应 | `new`、`fromBytes`、`fromPath`、`rgba`、`size` |
| `menu.CheckMenuItem` | 受限 | `new`、`text`、`setText`、`isEnabled`、`setEnabled`、`setAccelerator`、`isChecked`、`setChecked` |
| `menu.IconMenuItem` | 受限 | `new`、`text`、`setText`、`isEnabled`、`setEnabled`、`setAccelerator`、`setIcon` |
| `menu.Menu` | 受限 | `new`、`default`、`append`、`prepend`、`insert`、`remove`、`removeAt`、`items` |
| `menu.Menu` | 受限 | `get`、`popup`、`setAsAppMenu`、`setAsWindowMenu` |
| `menu.MenuItem` | 受限 | `new`、`text`、`setText`、`isEnabled`、`setEnabled`、`setAccelerator` |
| `menu.MenuItemBase` | 受限 | `id` |
| `menu.PredefinedMenuItem` | 受限 | `new`、`text`、`setText` |
| `menu.Submenu` | 受限 | `new`、`text`、`setText`、`isEnabled`、`setEnabled`、`append`、`prepend`、`insert` |
| `menu.Submenu` | 受限 | `remove`、`removeAt`、`items`、`get`、`popup`、`setAsWindowsMenuForNSApp`、`setAsHelpMenuForNSApp`、`setIcon` |
| `mocks` | 受限 | `mockIPC`、`mockWindows` |
| `mocks` | 对应 | `mockConvertFileSrc`、`clearMocks` |
| `path` | 对应 | `appConfigDir`、`appDataDir`、`appCacheDir`、`audioDir`、`desktopDir`、`documentDir`、`downloadDir`、`videoDir` |
| `path` | 对应 | `appLocalDataDir`、`cacheDir`、`configDir`、`dataDir`、`executableDir`、`fontDir`、`homeDir`、`localDataDir` |
| `path` | 对应 | `pictureDir`、`publicDir`、`resourceDir`、`runtimeDir`、`templateDir`、`appLogDir`、`tempDir`、`sep` |
| `path` | 对应 | `delimiter`、`resolve`、`normalize`、`join`、`dirname`、`extname`、`basename`、`isAbsolute` |
| `path` | 受限 | `resolveResource`、`resolveExternalBin` |
| `tray.TrayIcon` | 受限 | `getById`、`removeById`、`new`、`setIcon`、`setNativeIcon`、`setMenu`、`setTooltip`、`setTitle` |
| `tray.TrayIcon` | 受限 | `setVisible`、`setTempDirPath`、`setIconTemplated`、`setIconAsTemplate`、`setIconWithAsTemplate`、`setMenuOnLeftClick`、`setShowMenuOnLeftClick`、`setShowMenuOnRightClick` |
| `tray.TrayIcon` | 受限 | `showMenu` |
| `webview` | 受限 | `getCurrentWebview`、`getAllWebviews` |
| `webview.Webview` | 受限 | `constructor`、`getByLabel`、`getCurrent`、`getAll`、`listen`、`once`、`emit`、`emitTo` |
| `webview.Webview` | 受限 | `position`、`size`、`close`、`setSize`、`setPosition`、`setFocus`、`setAutoResize`、`hide` |
| `webview.Webview` | 受限 | `show`、`setZoom`、`reparent`、`clearAllBrowsingData`、`setBackgroundColor`、`onDragDropEvent` |
| `webviewWindow` | 受限 | `getCurrentWebviewWindow`、`getAllWebviewWindows` |
| `webviewWindow.WebviewWindow` | 受限 | `constructor`、`getByLabel`、`getCurrent`、`getAll`、`listen`、`once`、`setBackgroundColor` |
| `window` | 对应 | `getCurrentWindow`、`getAllWindows`、`currentMonitor`、`primaryMonitor`、`availableMonitors`、`cursorPosition` |
| `window` | 受限 | `monitorFromPoint` |
| `window.CloseRequestedEvent` | 受限 | `constructor` |
| `window.CloseRequestedEvent` | 对应 | `preventDefault`、`isPreventDefault` |
| `window.Window` | 对应 | `isMaximized`、`isDecorated`、`isVisible`、`title`、`setTitle`、`maximize`、`unmaximize`、`toggleMaximize` |
| `window.Window` | 对应 | `minimize`、`unminimize`、`show`、`hide`、`setDecorations`、`setFocus`、`getByLabel`、`getAll` |
| `window.Window` | 对应 | `getFocusedWindow`、`listen`、`once`、`emit`、`emitTo`、`scaleFactor`、`innerPosition`、`outerPosition` |
| `window.Window` | 对应 | `innerSize`、`outerSize`、`isFullscreen`、`isMinimized`、`isFocused`、`isResizable`、`isMaximizable`、`isMinimizable` |
| `window.Window` | 对应 | `isClosable`、`theme`、`isAlwaysOnTop`、`requestUserAttention`、`setResizable`、`isEnabled`、`setMaximizable`、`setMinimizable` |
| `window.Window` | 对应 | `setClosable`、`destroy`、`setAlwaysOnTop`、`setSize`、`setMinSize`、`setMaxSize`、`setSizeConstraints`、`setFullscreen` |
| `window.Window` | 对应 | `setFocusable`、`onResized`、`onMoved`、`onFocusChanged` |
| `window.Window` | 受限 | `getCurrent`、`close`、`startDragging`、`constructor`、`center`、`setEnabled`、`setShadow`、`setEffects` |
| `window.Window` | 受限 | `clearEffects`、`setAlwaysOnBottom`、`setContentProtected`、`setPosition`、`setFullscreenOnMonitor`、`setSimpleFullscreen`、`setIcon`、`setSkipTaskbar` |
| `window.Window` | 受限 | `setCursorGrab`、`setCursorVisible`、`setCursorIcon`、`setBackgroundColor`、`setCursorPosition`、`setIgnoreCursorEvents`、`startResizeDragging`、`setBadgeCount` |
| `window.Window` | 受限 | `setBadgeLabel`、`setOverlayIcon`、`setProgressBar`、`setVisibleOnAllWorkspaces`、`setTitleBarStyle`、`setTheme`、`onCloseRequested`、`onDragDropEvent` |
| `window.Window` | 受限 | `onScaleChanged`、`onThemeChanged` |
| `window.Window` | 移动端 | `activityName`、`sceneIdentifier` |

## 内置事件

[TauriEvent](https://v2.tauri.app/reference/javascript/api/namespaceevent/) 的 16 个名称映射到 [SystemEvent](../packages/api/src/event.ts)，通过 listenSystem 订阅。每个名称均有[投递及撤权测试](../tests/contracts/test_desktop_resources.py)。原生源按后端支持，特别是系统挂起、恢复、屏幕切换与拖放需在真实桌面复验。

| 类别 | 可声明订阅的事件 |
| --- | --- |
| 生命周期 | WINDOW_CREATED、WINDOW_CLOSE_REQUESTED、WINDOW_DESTROYED、WEBVIEW_CREATED |
| 尺寸和外观 | WINDOW_RESIZED、WINDOW_MOVED、WINDOW_SCALE_FACTOR_CHANGED、WINDOW_THEME_CHANGED |
| 激活状态 | WINDOW_FOCUS、WINDOW_BLUR、WINDOW_SUSPENDED、WINDOW_RESUMED |
| 拖放 | DRAG_ENTER、DRAG_OVER、DRAG_DROP、DRAG_LEAVE |
