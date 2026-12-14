import test from "node:test";
import assert from "node:assert/strict";
import { mockIPC, mockWindows, mockConvertFileSrc, clearMocks } from "../dist/mocks.js";
import { convertFileSrc, invoke, isSerpens, Resource, Binary, transformCallback } from "../dist/core.js";
import { emitTo, emit, listenEvent, SystemEvent } from "../dist/event.js";

test("mock routes the same scoped envelope as a live document", async t => {
  t.after(clearMocks);
  const windows = mockWindows("main", "other");
  windows.select("other");
  const seen = [];
  const stop = await listenEvent("work", value => { seen.push(value); });
  windows.select("main");
  assert.equal(await emitTo("other", "work", 42), 1);
  assert.deepEqual(seen, [{source: "main", event: "work", target: "other", payload: 42}]);
  await assert.rejects(emit("tauri://resize", {}), /INVALID_ARGUMENT/);
  await stop();
  assert.equal(await emit("work"), 0);
  assert.equal(new Set(Object.values(SystemEvent)).size, 16);
  mockConvertFileSrc();
  assert.match(await convertFileSrc("test.png"), /^blob:/);
  clearMocks();
  assert.equal(isSerpens(), false);
});

test("callbacks, aborts, binary chunks and cleanup", async t => {
  t.after(clearMocks);
  const values = [];
  const once = transformCallback(v => values.push(v), true);
  once(1);
  once(2);
  assert.deepEqual(values, [1]);
  const actions = [];
  mockIPC((command, {action, options}) => {
    actions.push([action, options.offset]);
    if (action === "create") return "abc";
    assert.equal(command, "serpens.resource");
  });
  await assert.rejects(invoke("cancel", {}, {signal: AbortSignal.abort()}), /CANCELLED/);
  const blob = await Binary.fromBytes(new Uint8Array(16385));
  assert.ok(blob instanceof Resource);
  await Promise.all([blob.close(), blob.close()]);
  assert.deepEqual(actions, [["create", undefined], ["write", 0], ["write", 16384], ["close", undefined]]);
});
