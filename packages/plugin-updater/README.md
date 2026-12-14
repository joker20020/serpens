# Serpens Updater

Install the TypeScript client and enable the Python backend in your Serpens project.

```sh
npm install @serpens-app/api @serpens-app/plugin-updater
npm run serpens -- plugin add serpens-updater
```

Configure your signed update feed, public verification key and channel permissions
in the [updater guide](https://github.com/joker20020/serpens/blob/main/docs/updater.md).

```ts
import { updater } from "@serpens-app/plugin-updater"

const update = await updater.check("stable")
console.log(update.state, update.version)
```

The client also exposes `status`, `onChange`, `download` and `install`.
Request user confirmation before installing an update.
