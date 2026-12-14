# 全局快捷键

使用 Serpens 0.4.0 和快捷键插件 0.1.0。Windows 11 x64 通过 [RegisterHotKey](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-registerhotkey) 注册，UI 线程收到 [WM_HOTKEY](https://learn.microsoft.com/en-us/windows/win32/inputdev/wm-hotkey) 后按注册所有者投递。当前只报告 `Pressed`，启用 `MOD_NOREPEAT`。Windows 暂不提供按键释放事件。

## Linux 与 macOS

- Ubuntu X11 使用 Python Xlib 注册根窗口被动抓取，包括 Caps Lock、Num Lock 和 Scroll Lock 的组合。键位冲突会回滚该批注册。按下和释放分别产生 `Pressed` 与 `Released`。
- Wayland 调用 [GlobalShortcuts 门户](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.GlobalShortcuts.html)，每个动作建立独立会话。用户可以拒绝或重设快捷键，事件中的 `shortcut` 取门户报告的实际描述。用户拒绝返回 `DENIED`，无门户、服务错误或等待超时返回 `UNAVAILABLE`。会话关闭或服务重启会丢失登记，应用需重新查询。请始终保留窗口或托盘入口。
- macOS 使用 Carbon 注册系统热键，在 AppKit 主线程转发按下和释放。字母、数字按美式 ANSI 键位解析，系统保留键或冲突返回 `UNAVAILABLE`。

[原生验收](../tests/platforms/test_unix_plugins.py)在 Xvfb 使用真实键盘事件，Weston 仅覆盖缺少门户的路径，macOS 覆盖注册与释放。实际 Wayland 授权、重绑定、系统保留键和实体键盘仍需在目标机器逐项验证。

## 安装

```sh
npm install @serpens-app/plugin-global-shortcut
npm run serpens -- plugin add serpens-global-shortcut
```

## 从本地包安装

按[本地产物构建与创建项目](release.md#用本地产物验证安装入口)构建同版 API、CLI、脚手架和框架 wheel，创建 Vue 或 React 项目，执行到首次 `uv sync`。可跳过 notes 插件。在 Serpens 仓库根目录继续执行以下命令，保留刚才构建的 `packages/api/dist`。

```sh
uv build --wheel --out-dir .artifacts/distribution plugins/global-shortcut
npm ci --prefix packages/plugin-global-shortcut
npm test --prefix packages/plugin-global-shortcut
npm pack ./packages/plugin-global-shortcut --ignore-scripts --pack-destination .artifacts/distribution
```

切回应用根目录，将路径换成上述产物的实际位置。纯 Python 调用只需要安装 wheel，使用 [Python CLI](plugins.md#通过-cli-安装) 即可。

```sh
npm install "/path/to/serpens-app-plugin-global-shortcut-0.1.0.tgz"
npm run serpens -- plugin add "/path/to/serpens_global_shortcut-0.1.0-py3-none-any.whl"
```

CLI 写入 `[plugins.shortcuts]`。在 `src-serpens/serpens.toml` 增加动作映射，动作 ID 以英文字母开头，后续可使用英文字母、数字、下划线和连字符。

```toml
[plugins.shortcuts.options.bindings]
restore = "Ctrl+Alt+Shift+F8"
```

至少选择一个修饰键，可选 Ctrl、Alt、Shift。Control 映射到 Ctrl。CommandOrControl 和 CmdOrCtrl 在 macOS 映射到 Command，在其他平台映射到 Ctrl。macOS 还接受 Command、Cmd 和 Option。主键支持 A–Z、0–9、F1–F11、Enter 和 Space。重复的修饰键、未支持的按键以及多个动作共用同一组合键会导致插件初始化失败。

## 授权与调用

将[示例权限](../examples/global-shortcut/capabilities.toml)合并到 `src-serpens/capabilities.toml` 中对应的主窗口，按部署目标设置 `platforms`，可选 `windows`、`linux`、`macos`。保留模板的 `app:ping`。每条快捷键授权都只允许动作 ID，例如 `allow = ["restore"]`。应用安装插件时不会自动增加窗口权限。

| TypeScript 操作 | 所需权限 | 作用范围 |
| --- | --- | --- |
| `register` | `shortcuts:listen`、`shortcuts:register` | 先订阅再注册，接受单个或一组 ID |
| `isRegistered` | `shortcuts:query` | 仅查询当前文档自己的注册 |
| `unregister` | `shortcuts:unregister` | 注销当前文档的指定 ID 或一组 ID |
| `unregisterAll` | `shortcuts:unregister` | 注销本模块在当前文档中登记的动作 |

```ts
import { register, isRegistered, unregister } from "@serpens-app/plugin-global-shortcut";
import { getCurrentWindow } from "@serpens-app/api/window";

const current = getCurrentWindow();
await register("restore", async ({ action, shortcut, id, state }) => {
  if (state !== 'Pressed') return;
  console.log(action, shortcut, id, state);
  await current.unminimize();
  await current.setFocus();
});

export async function disable() {
  if (await isRegistered("restore")) await unregister("restore");
}
```

恢复和聚焦分别需要 `serpens:window-control` 的 `unminimize`、`set-focus` 授权。隐藏窗口会保留注册，导航、重载或关窗会触发清理。[完整托盘示例与双模式手测](../examples/global-shortcut/README.md)包含备用恢复方式。

## Python 应用级注册

插件激活后，在宿主 UI 线程从创建项目时的 `App` 实例取服务。下例适用于在后端异步命令中调度操作，`context.app` 是用于调度的 AppHandle。仅在受信任的应用逻辑中建立应用级绑定，若从页面触发该逻辑，应用命令也需要自己的权限。

```python
import asyncio

async def bind_restore(app, context):
    shortcuts = app.plugin("shortcuts")
    def bind():
        return shortcuts.register("restore", lambda event: print(event["shortcut"]))
    return await asyncio.wrap_future(context.app.run_on_ui(bind))
```

回调应当同步且短小。Python 服务还提供 `is_registered("restore")`、`unregister("restore")` 和 `unregister_all()`。应用级绑定在文档重载后继续有效，插件退出时释放。为同一动作选择一个所有者，避免与前端重复注册。

## 失败与重试

批量命令采用 `each-of`，宿主检查全部动作再执行。空批次、重复 ID、非字符串项会被拒绝。任一动作无权访问则整批返回 `PERMISSION_DENIED`，不调用系统接口。订阅与命令分别授权。其他文档无法查询到或注销调用方的注册。

Python 注册与注销返回 `{"ok": True, "code": ""}` 或带错误码的失败结果，TypeScript 将失败转为异常。遇到 `UNKNOWN_ACTION` 检查映射，`ALREADY_REGISTERED` 检查所有者，`NOT_REGISTERED` 检查当前文档的状态。遇到 `UNAVAILABLE` 时检查系统占用，原生注册中途失败会撤销本批新增项。若报告 `ROLLBACK_FAILED` 或 `RELEASE_FAILED`，部分注册可能仍存在，应检查各动作状态并保留备用入口。

[契约测试](../tests/contracts/test_shortcuts.py)覆盖解析、权限和清理。[Windows 端到端测试](../tests/e2e/test_global_shortcut.py)使用独立进程核实系统占用和释放，并投递线程消息验证事件路由。实际键盘、前台应用切换和按住去重仍需手动验证。
