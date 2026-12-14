# @serpens-app/api

Typed ES modules for Serpens desktop applications. Install the package in the frontend project.

```sh
npm install @serpens-app/api
```

The Vue and React starters include the API. The Serpens desktop host supplies the bridge and checks every request against the current window's capabilities. Use `isSerpens()` to guard calls in a browser preview or during server-side rendering.

```ts
import { invoke, isSerpens } from "@serpens-app/api/core";

if (isSerpens()) {
  const reply = await invoke<{ message: string }>(
    "app.ping",
    { scope: "desktop", name: "Ada" },
    { timeoutMs: 3000 },
  );
  console.log(reply.message);
}
```

Pass an `AbortSignal` in `options.signal` to cancel a command. The generic type describes the expected reply. Python validates incoming arguments and enforces the declared scope.

```ts
import { listen } from "@serpens-app/api/event";
import { appDataDir } from "@serpens-app/api/path";

const stop = await listen<{ collection: string }>(
  "notes.changed", { collection: "personal" }, event => console.log(event.collection),
);
await stop();
const directory = await appDataDir();
```

The event example requires a registered topic and matching grant. Directory queries require `serpens:path-resolve` for the requested directory. An unavailable directory returns `null`. Unauthorized calls reject with `PERMISSION_DENIED`. Outside the desktop bridge calls reject with `SERPENS_UNAVAILABLE`.

The root entry exports `invoke`, `isSerpens`, `listen`, a `path` namespace and the public types. All entries share the existing desktop session.
