# Serpens Updater

Install the TypeScript client and enable the Python backend in your Serpens project.

Serpens 0.5 Windows installers use versioned directories. Upgrade the Python
backend to `serpens-updater>=0.1.2` before building the app. Existing projects
can run `uv add "serpens-updater>=0.1.2"` inside `src-serpens/`.

```sh
npm install @serpens-app/api @serpens-app/plugin-updater
npm run serpens -- plugin add serpens-updater
```

Configure your signed update feed, public verification key and channel permissions
in the [updater guide](https://github.com/joker20020/serpens/blob/main/docs/updater.md).

```ts
import { updater, type UpdateEvent } from "@serpens-app/plugin-updater"

const stop = await updater.onChange("stable", (event: UpdateEvent) => {
  console.log(event.channel, event.state, event.downloadedBytes)
})
const update = await updater.check("stable")
console.log(update.state, update.version)
await stop()
```

The client also exposes `status`, `onChange`, `download` and `install`.
Request user confirmation before installing an update.
