import assert from "node:assert/strict";
import test from "node:test";
import * as api from "@serpens-app/api";
import { onOpen } from "@serpens-app/api/activation";
import { invoke, isSerpens } from "@serpens-app/api/core";
import { listen, once } from "@serpens-app/api/event";
import * as path from "@serpens-app/api/path";
import { getCurrentWindow } from "@serpens-app/api/window";
import { getVersion } from "@serpens-app/api/app";

test("activation subscriptions scope each kind by route", async t => {
  const calls = [];
  const handler = () => {};
  globalThis.window = { serpens: { invoke() {}, async listen(topic, filter, callback) {
    calls.push([topic, filter, callback]);
    return () => calls.push("stop");
  } } };
  t.after(() => { delete globalThis.window; });
  const stop = await onOpen("url", "open-note", handler);
  await stop();
  await api.activation.onOpen("file", "note", handler);
  assert.deepEqual(calls, [
    ["serpens.activation.url", { route: "open-note" }, handler],
    "stop",
    ["serpens.activation.file", { route: "note" }, handler],
  ]);
});

test("window operations use only the current session and typed app getters", async (t) => {
  const calls = [];
  globalThis.window = { serpens: {
    listen() {},
    async invoke(command, args) { calls.push([command, args]); return true; },
  } };
  t.after(() => { delete globalThis.window; });
  await getVersion();
  const current = getCurrentWindow();
  await current.setDecorations(false);
  await current.toggleMaximize();
  await current.setTitle("Test");
  await api.tray.restoreMainWindow();
  assert.deepEqual(calls, [
    ["serpens.app.info", { field: "version" }],
    ["serpens.window.control", { action: "set-decorations", value: "false" }],
    ["serpens.window.control", { action: "toggle-maximize", value: "" }],
    ["serpens.window.control", { action: "set-title", value: "Test" }],
    ["serpens.tray.action", { action: "open" }],
  ]);
});

test("imports outside the WebView and looks up the bridge at call time", async (t) => {
  assert.equal(isSerpens(), false);
  await assert.rejects(invoke("test"), /SERPENS_UNAVAILABLE/);
  await assert.rejects(listen("test", {}, () => {}), /SERPENS_UNAVAILABLE/);
  await assert.rejects(path.appDataDir(), /SERPENS_UNAVAILABLE/);
  globalThis.window = {};
  t.after(() => { delete globalThis.window; });
  const options = { signal: new AbortController().signal, timeoutMs: 1234 };
  const args = { scope: "desktop" };
  window.serpens = {
    invoke(command, params, request) {
      assert.equal(command, "app.ping");
      assert.equal(params, args);
      assert.equal(request, options);
      return Promise.resolve(42);
    },
    listen() {},
  };
  assert.equal(api.isSerpens(), true);
  assert.equal(await api.invoke("app.ping", args, options), 42);
});

test("passes the filter and handler to the same bridge and unsubscribes", async (t) => {
  let closed = false;
  const filter = { collection: "work" };
  const handler = () => {};
  globalThis.window = { serpens: {
    invoke() {},
    async listen(topic, params, callback) {
      assert.equal(topic, "notes.changed");
      assert.equal(params, filter);
      assert.equal(callback, handler);
      return async () => { closed = true; };
    },
  } };
  t.after(() => { delete globalThis.window; });
  const stop = await listen("notes.changed", filter, handler);
  await stop();
  assert.equal(closed, true);
});

test("once reserves the first delivery, allows early cancellation and cleans up after failures", async (t) => {
  let deliver;
  let closed = 0;
  const seen = [];
  globalThis.window = { serpens: {
    invoke() {},
    async listen(topic, filter, handler) {
      assert.equal(topic, "notes.changed");
      assert.deepEqual(filter, { collection: "work" });
      deliver = handler;
      return async () => { closed++; };
    },
  } };
  t.after(() => { delete globalThis.window; });
  const filter = { collection: "work" };
  const stop = await once("notes.changed", filter, async value => {
    await Promise.resolve();
    seen.push(value);
  });
  await Promise.all([deliver(1), deliver(2)]);
  await stop();
  assert.deepEqual(seen, [1]);
  assert.equal(closed, 1);
  const cancel = await api.once("notes.changed", filter, () => assert.fail());
  await cancel();
  await deliver(3);
  assert.equal(closed, 2);
  await once("notes.changed", filter, () => { throw new Error("failed"); });
  await assert.rejects(deliver(4), /failed/);
  assert.equal(closed, 3);
});

test("all directory queries use the scoped path command and preserve errors and null", async (t) => {
  const seen = [];
  globalThis.window = { serpens: {
    listen() {},
    async invoke(command, { directory }) {
      assert.equal(command, "serpens.path.resolve");
      seen.push(directory);
      if (directory === "music") throw new Error("PERMISSION_DENIED");
      return null;
    },
  } };
  t.after(() => { delete globalThis.window; });
  for (const [name, resolve] of Object.entries(path)) {
    assert.equal(api.path[name], resolve);
    if (!name.endsWith("Dir")) continue;
    if (name === "audioDir") await assert.rejects(resolve(), /PERMISSION_DENIED/);
    else assert.equal(await resolve(), null);
  }
  assert.deepEqual(seen.sort(), ["app-cache", "app-config", "app-data", "desktop", "documents",
    "downloads", "music", "videos", ...["app-local-data","cache","config","data","executable","fonts","home","local-data","pictures","public","resources","runtime","templates","app-log","temp"]].sort());
});
