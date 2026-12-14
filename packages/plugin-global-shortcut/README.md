# @serpens-app/plugin-global-shortcut

Development preview for Serpens 0.4.0 on Windows 11 x64, Ubuntu 24.04 and macOS. Install the matching Python plugin wheel, enable the plugin and declare allowed shortcuts in the application manifest. Install this package alongside `@serpens-app/api`.

```ts
import { register, isRegistered, unregister, unregisterAll } from "@serpens-app/plugin-global-shortcut";

await register("restore", event => console.log(event.shortcut, event.state));
if (await isRegistered("restore")) await unregister("restore");
await unregisterAll();
```

Use the action ID declared in `[plugins.shortcuts.options.bindings]`. Each registration needs both `shortcuts:listen` and `shortcuts:register` for that action. Queries and explicit removal need `shortcuts:query` and `shortcuts:unregister` respectively. Batch operations accept an array of action IDs. Unregistering all affects only registrations made through this module in this document. Reloading or closing the document releases its registrations.

The Windows backend reports `Pressed` only. X11, Wayland and macOS also report `Released`. Wayland requires a GlobalShortcuts portal and may use the combination selected by the user. If the desktop revokes a grant, call `isRegistered` before re-registering. `CmdOrCtrl` maps to Command on macOS and Ctrl elsewhere. A successful registration does not imply that a particular keyboard layout or a remote desktop session delivers the expected combination. Application-level hotkeys can conflict with other software. Handle errors and keep an alternative way to restore the window.
