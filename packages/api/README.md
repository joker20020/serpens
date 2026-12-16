# @serpens-app/api

Use the same version of `@serpens-app/api`, `@serpens-app/cli` and the Python
`serpens-desktop` package. Serpens 0.5 compiles application modules with Cython
by default. Existing IPC calls work in both native and source builds.

Import the `window`, `webview`, `webviewWindow`, `dpi`, `menu`, `tray`, `image`, `mocks` and `app` subpaths for desktop features. See [desktop permissions](https://github.com/joker20020/serpens/blob/main/docs/desktop-api.md) and [scoped events and resources](https://github.com/joker20020/serpens/blob/main/docs/ipc-resources.md).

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

## Window and tray controls

Use `@serpens-app/api/app`, `@serpens-app/api/window` and `@serpens-app/api/tray` with the matching Python framework. To keep the Windows taskbar visible when maximizing a resizable frameless window, update `serpens-desktop` to 0.4.2 and rebuild the application.

```ts
import { getCurrentWindow } from "@serpens-app/api/window";
import { getVersion } from "@serpens-app/api/app";

const current = getCurrentWindow();
await current.setTitle(await getVersion());
await current.setDecorations(false);
```

Grant `serpens:app-info` for `version` and `serpens:window-control` for `set-title` and `set-decorations`. Supply custom window controls when disabling native decorations. Only the configured tray window can call `restoreMainWindow()`, `dismissMenu()` and `exitApp()` from the tray module with matching `serpens:tray-action` grants.

The event module also exports `once(topic, filter, handler)`. It uses the same grants and filters as `listen`. It returns an asynchronous cancellation function and removes the subscription after the first matching handler finishes, even if the handler throws.

The root entry exports `invoke`, `isSerpens`, `listen`, `once`, `getCurrentWindow`, the `app`, `activation`, `tray` and `path` namespaces, and the public types. All entries share the existing desktop session.

### Installed Windows apps

```ts
import { onOpen } from "@serpens-app/api/activation";

const stop = await onOpen("url", "open-note", ({ value, requestId }) => {
  const id = new URL(value).searchParams.get("id");
  if (id && /^[0-9]{1,12}$/.test(id)) console.log("Received note request", requestId);
});
// Call await stop() when the component unmounts.
```

Configure the route in the app manifest. Grant `serpens:open-url` for its ID. The file equivalent is `onOpen("file", "note", handler)` with `serpens:open-file`. Callers receive a path or URL. File access requires separate authorization. Handle cold and subsequent launches with the same subscription, and use `requestId` to recognize redeliveries after a document reload.
