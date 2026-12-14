import assert from "node:assert/strict";
import test from "node:test";
import * as notifications from "@serpens-app/plugin-notifications";

test("scopes operations independently and never requests permission implicitly", async t => {
  const calls = [];
  globalThis.window = {serpens: {
    async invoke(command, args) {
      calls.push([command, args]);
      if (command === "notifications.request") throw new Error("PERMISSION_DENIED");
      return {state: "unknown", code: ""};
    },
    async listen(topic, filter) {
      calls.push([topic, filter]);
      return () => calls.push("stopped");
    },
  }};
  t.after(() => { delete globalThis.window; });
  const category = "reminder";
  assert.equal(await notifications.isPermissionGranted(category), false);
  await notifications.sendNotification({category, id: "n", title: "Hello"});
  await notifications.cancelNotification(category, "n");
  const stop = await notifications.onAction(category, () => {});
  await stop();
  await notifications.onClose(category, () => {});
  await assert.rejects(notifications.requestPermission(category), /PERMISSION_DENIED/);
  assert.deepEqual(calls, [
    ["notifications.status", {category}],
    ["notifications.send", {category, id: "n", title: "Hello", body: "", icon: "", action: ""}],
    ["notifications.cancel", {category, id: "n"}],
    ["notifications.action", {category}], "stopped", ["notifications.closed", {category}],
    ["notifications.request", {category}],
  ]);
});
