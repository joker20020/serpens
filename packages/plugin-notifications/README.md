# @serpens-app/plugin-notifications

Install alongside `@serpens-app/api` and the matching Python wheel `serpens-notifications`. Declare the category and optional actions under `[plugins.notifications.options.categories]` and grant the calling window each required capability.

```ts
import { requestPermission, sendNotification } from "@serpens-app/plugin-notifications"

export async function notify() {
  const category = "reminder"
  const permission = await requestPermission(category)
  if (permission.state === "denied" || permission.state === "unsupported") return permission
  return sendNotification({ category, id: "export", title: "Export completed" })
}
```

Call `notify` from a user interaction. macOS requires an identifiable application bundle and may show an authorization prompt. Windows uses installed app identity. Linux uses a desktop notification service and can return `unknown` for permission status. A successful submission cannot guarantee that a banner was displayed.

See the [configuration, capability and testing guide](https://github.com/joker20020/serpens/blob/main/docs/notifications.md).
