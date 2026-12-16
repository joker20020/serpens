# @serpens-app/plugin-desktop

Typed clients for opt-in Serpens desktop plugins. Install `@serpens-app/api` and `@serpens-app/plugin-desktop` in the frontend. Install the matching Python plugins and grant each required capability to the intended windows.

```ts
import { updater } from "@serpens-app/plugin-desktop"

const stop = await updater.onChange("stable", event => {
  console.log(event.channel, event.state)
})
await updater.check("stable")
await stop()
```

For Serpens 0.5 Windows installers, use Python `serpens-updater>=0.1.2` to handle versioned installation paths.

[Desktop plugins](https://github.com/joker20020/serpens/blob/main/docs/desktop-plugins.md) · [Signed updater setup](https://github.com/joker20020/serpens/blob/main/docs/updater.md)
