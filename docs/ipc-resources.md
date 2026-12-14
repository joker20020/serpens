# 定向事件、Channel 与资源

开发版 `@serpens-app/api` 的 Brownfield 与 Isolation 都由 Python 宿主核对当前文档、窗口、来源、权限和作用域。前端不能伪造来源。消息路径和会话撤销参阅 [IPC 安全模型](ipc-security.md)。

## 两个窗口之间发送

将 `main` 与 `other` 加入 `[app].windows`，将以下规则追加到 `src-serpens/capabilities.toml`。

```toml
[[capabilities]]
windows = ["main"]
platforms = ["windows", "linux", "macos"]
origin = "app"
[[capabilities.grants]]
permission = "serpens:event-send"
allow = ["work@other"]

[[capabilities]]
windows = ["other"]
platforms = ["windows", "linux", "macos"]
origin = "app"
[[capabilities.grants]]
permission = "serpens:event-listen"
allow = ["work"]
[[capabilities.grants]]
permission = "serpens:system-listen"
allow = ["tauri://resize", "tauri://webview-created"]
```

```ts
import { listenEvent, listenSystem, SystemEvent, emitTo } from "@serpens-app/api/event"

// 在 other 页面挂载时订阅，组件卸载时调用返回的函数
const stopWork = await listenEvent<number>("work", ({ source, payload }) => console.log(source, payload))
const stopResize = await listenSystem(SystemEvent.WINDOW_RESIZED, event => console.log(event.payload))
// main 页面在 other 订阅完成后执行
const deliveries = await emitTo("other", "work", 42)
```

返回值表示已发送的订阅数，没有匹配时为零。处理结束后桥发送确认。队列容量不足返回 `BUSY`。广播使用 `emit("work", value)`，需要独立的字面作用域 `work@*`。窗口与嵌入视图使用共同的标签空间。自定义名称不能占用 `serpens.` 或 `tauri://`。16 个系统事件及来源限制见[清单](tauri-api-index.md#内置事件)。

## 命令进度

为调用窗口添加 `serpens:channel` 的 `receive` 以及自定义 `app:stream` 的 `small`。在 Python 应用工厂注册命令。

```python
@app.command("app.stream", permission="app:stream", scope="scope",
             params={"scope": str, "channel": str}, with_context=True)
async def stream(*, context, channel, scope):
    context.check_cancelled()
    return await context.send(channel, {"done": 1})
```

```ts
import { Channel, invoke } from "@serpens-app/api/core"

const channel = new Channel<{done: number}>(value => console.log(value.done))
const abort = new AbortController()
try {
  await invoke("app.stream", { scope: "small", channel: await channel.ready() }, { signal: abort.signal })
} finally {
  await channel.close()
}
```

中止任务调用 `abort.abort()`。关闭通道停止订阅，任务取消需单独触发。通道 ID 在发起文档内分流，不能充当权限。队列有界，后端应检查投递数量，必要时通过业务协议确认或重试。

## 数据和权限

| 授权 | 作用域 | 行为 |
| --- | --- | --- |
| `serpens:resource` | 按需授予 `create`、`write`、`size`、`read`、`image`、`close` | 单个缓冲区上限 8 MiB，按 16 KiB 分块顺序追加。RGBA 必须恰好为宽 × 高 × 4 字节 |
| `serpens:asset` | 例如 `assets/logo.png` | 打开或定位 `build.resources` 声明的项目文件，或解析 `build.external_bins` 声明的程序。解析不执行程序 |
| `serpens:permission-query` | 允许查询的权限名 | `checkPermissions` 返回当前主体有效的 allow / deny。插件的权限请求仍受静态授权及系统同意限制 |
| `serpens:path-operation` | 例如 `join`、`basename`、`normalize` | 在宿主按当地系统的路径语义处理字符串 |

`Binary.fromBytes`、`Image.new`、`Image.fromBytes` 和 `Image.fromPath` 返回当前文档的资源。用完在 finally 中 `await image.close()`。重载、销毁后旧句柄失效。`await convertFileSrc(name)` 还需要 `size`、`read`、`close`，返回浏览器 Blob URL。用完调用 `URL.revokeObjectURL(url)`。在前端单测里使用 [mocks](../packages/api/src/mocks.ts)，结束后调用 `clearMocks()`。权限和背压使用[真实双窗口测试](../tests/e2e/test_desktop_ipc.py)。
